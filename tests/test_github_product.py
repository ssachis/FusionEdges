import io
import json
import os
import tarfile
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch
from fusionedges import github_api as gh,github_auth as auth,github_publish as pub

TOKEN='test_token_'+('x'*32)

class ArchiveTests(unittest.TestCase):
    def tar(self,name,link=False):
        b=io.BytesIO()
        with tarfile.open(fileobj=b,mode='w:gz') as tf:
            m=tarfile.TarInfo(name)
            if link:m.type=tarfile.SYMTYPE;m.linkname='/etc/passwd';tf.addfile(m)
            else:m.size=3;tf.addfile(m,io.BytesIO(b'abc'))
        return b.getvalue()
    def test_archive_links_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(gh.GitHubError):gh.extract_archive(self.tar('repo/a',True),Path(d)/'out')
    def test_parent_path_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(gh.GitHubError):gh.extract_archive(self.tar('repo/../escape'),Path(d)/'out')
    def test_normal_archive_preserves_file(self):
        with tempfile.TemporaryDirectory() as d:
            gh.extract_archive(self.tar('repo/src/a.js'),Path(d)/'out')
            self.assertEqual((Path(d)/'out/src/a.js').read_bytes(),b'abc')
    def test_anonymous_transport_does_not_send_token(self):
        client=gh.Client();seen=[]
        class Response:
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self,*a):return b'{}'
        with patch.object(client._opener,'open',side_effect=lambda req,**kw:seen.append(req) or Response()):client.request('GET','/repos/other/donor')
        self.assertNotIn('Authorization',dict(seen[0].header_items()))
    def test_api_does_not_accept_an_external_path(self):
        with self.assertRaises(gh.GitHubError):gh.Client(TOKEN).request('GET','//evil.example')

class AuthTests(unittest.TestCase):
    def test_session_exposes_no_credential_and_rotates_on_connection(self):
        sessions=auth.Sessions('http://127.0.0.1:8101');old=sessions.from_cookie('',True)
        with patch.object(auth.Client,'profile',return_value={'id':1,'login':'alice'}):new=sessions.connect(old,TOKEN)
        self.assertNotEqual(old['id'],new['id']);self.assertNotIn(old['id'],sessions.items)
        self.assertNotIn(TOKEN,json.dumps(sessions.public(new)));self.assertIn('HttpOnly',sessions.cookie(new))
    def test_local_services_do_not_overwrite_login_cookie(self):
        main=auth.Sessions('http://127.0.0.1:8101')
        setup=auth.Sessions('http://127.0.0.1:8110')
        a=main.from_cookie('',True);b=setup.from_cookie('',True)
        jar=main.cookie(a).split(';')[0]+'; '+setup.cookie(b).split(';')[0]
        self.assertNotEqual(main.cookie_name,setup.cookie_name)
        self.assertIs(main.from_cookie(jar),a)
        self.assertIs(setup.from_cookie(jar),b)

    def test_post_requires_same_origin_and_csrf(self):
        s=auth.Sessions('http://127.0.0.1:8101');session=s.from_cookie('',True)
        with self.assertRaises(gh.GitHubError):s.csrf(session,{'Origin':'https://evil.example','X-FusionEdges-CSRF':session['csrf']})
        with self.assertRaises(gh.GitHubError):s.csrf(session,{'Origin':s.origin})
        s.csrf(session,{'Origin':s.origin,'X-FusionEdges-CSRF':session['csrf']})
    def test_oauth_state_is_bound_to_browser_and_single_use(self):
        sessions=auth.Sessions('http://127.0.0.1:8101');a=sessions.from_cookie('',True);b=sessions.from_cookie('',True)
        with patch.dict(os.environ,{'FUSIONEDGES_GITHUB_CLIENT_ID':'id','FUSIONEDGES_GITHUB_CLIENT_SECRET':'secret'}):url=sessions.start(a)
        q=__import__('urllib.parse',fromlist=['parse_qs']).parse_qs(__import__('urllib.parse',fromlist=['urlparse']).urlparse(url).query)
        self.assertEqual(q['code_challenge_method'],['S256']);self.assertNotIn('secret',url)
        with self.assertRaises(gh.GitHubError):sessions.callback(b,'code',q['state'][0])
        with self.assertRaises(gh.GitHubError):sessions.callback(a,'code',q['state'][0])

class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.source=self.root/'source';self.source.mkdir();(self.source/'App.jsx').write_text('old')
        self.output=self.root/'workspace/output/run';self.project=self.output/'project';self.project.mkdir(parents=True)
        (self.project/'App.jsx').write_text('new')
        self.job={'id':'a'*24,'folder':str(self.root),'component':'navbar','target':{'repo':'me/site','id':1,'branch':'main','sha':'a'*40,'tree':'b'*40},
                  'donor':{'repo':'other/donor','url':'https://github.com/other/donor','sha':'c'*40,'license':{'spdx':'MIT','url':'https://github.com/other/donor/blob/main/LICENSE'}}}
        self.rec={'project':str(self.project),'checks':{'checks':{'build':{'label':'Builds','pass':True}}},'build':{'ok':True},'report':{'summary':'ready'}}
    def fake(self,moved=False):
        calls=[];target=self.job['target']
        class API:
            def repository(self,*a,**k):return {'id':1,'default_branch':'main'}
            def commit(self,*a):return {'sha':'d'*40 if moved else target['sha']}
            def request(self,method,path,data=None):
                calls.append((method,path,data))
                if '/git/trees/' in path:return {'tree':[{'type':'blob','path':'App.jsx','mode':'100755'}]}
                if path.endswith('/git/blobs'):return {'sha':'blob'}
                if path.endswith('/git/trees'):return {'sha':'tree'}
                if path.endswith('/git/commits'):return {'sha':'commit'}
                if '/git/ref/heads/' in path:raise gh.GitHubError('not found',404)
                if path.endswith('/git/refs'):return {'ref':data['ref']}
                if '/pulls?' in path:return []
                if path.endswith('/pulls'):return {'number':9,'html_url':'https://github.com/me/site/pull/9','draft':True,'state':'open'}
                raise AssertionError((method,path))
        return API(),calls
    def test_review_does_not_write_github_and_hash_covers_content(self):
        plan=pub.review(self.job,self.rec);self.assertTrue(plan['can_publish'])
        (self.project/'App.jsx').write_text('different')
        self.assertNotEqual(plan['digest'],pub.review(self.job,self.rec)['digest'])
    def test_approval_for_old_patch_is_rejected(self):
        plan=pub.review(self.job,self.rec);client,calls=self.fake()
        with self.assertRaises(gh.GitHubError):pub.publish(client,self.job,self.rec,plan,'wrong',lambda:None)
        self.assertEqual(calls,[])
    def test_only_new_branch_and_draft_pr_are_created(self):
        plan=pub.review(self.job,self.rec);client,calls=self.fake();pr=pub.publish(client,self.job,self.rec,plan,plan['digest'],lambda:None)
        self.assertTrue(pr['draft']);self.assertFalse(any('/merge' in p for m,p,d in calls))
        ref=next(d for m,p,d in calls if p.endswith('/git/refs'))
        self.assertTrue(ref['ref'].startswith('refs/heads/fusionedges/'));self.assertNotEqual(ref['ref'],'refs/heads/main')
        tree=next(d for m,p,d in calls if m=='POST' and p.endswith('/git/trees'))
        self.assertEqual(tree['base_tree'],'b'*40);self.assertEqual(tree['tree'][0]['mode'],'100755')
        self.assertFalse(any(m in ('PATCH','PUT','DELETE') for m,p,d in calls))
    def test_advanced_main_is_rejected_before_writing_objects(self):
        plan=pub.review(self.job,self.rec);client,calls=self.fake(True)
        with self.assertRaises(gh.GitHubError):pub.publish(client,self.job,self.rec,plan,plan['digest'],lambda:None)
        self.assertEqual(calls,[])
    def test_workflow_edits_block_publication(self):
        p=self.project/'.github/workflows/pwn.yml';p.parent.mkdir(parents=True);p.write_text('unrelated')
        review=pub.review(self.job,self.rec);self.assertFalse(review['can_publish']);self.assertIn('.github/workflows/pwn.yml',review['blocked_paths'])
    def test_omitted_existing_env_is_not_deleted_from_remote(self):
        (self.source/'.env').write_text('SECRET=abc')
        plan=pub.review(self.job,self.rec);self.assertNotIn('.env',[x['path'] for x in plan['files']])
    def test_new_secret_file_blocks_publication(self):
        (self.project/'.env').write_text('SECRET=abc')
        self.assertFalse(pub.review(self.job,self.rec)['can_publish'])
    def test_symlink_output_is_not_read_or_uploaded(self):
        (self.project/'leak.png').symlink_to('/etc/passwd')
        with self.assertRaises(gh.GitHubError):pub.review(self.job,self.rec)
    def test_deletions_and_binary_assets_are_in_review(self):
        (self.source/'remove.js').write_text('delete');(self.project/'image.png').write_bytes(b'\x00\xffpng')
        fs=pub.review(self.job,self.rec)['files'];self.assertTrue(any(f['status']=='deleted' for f in fs));self.assertTrue(any(f['binary'] for f in fs))

class RunPublishTests(unittest.TestCase):
    """Opening a PR for a finished run of the main interface."""
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.out=Path(self.tmp.name)/'output'
        self.rid='20261111-202717-prompt';self.folder=self.out/self.rid;self.project=self.folder/'project';self.project.mkdir(parents=True)
        (self.folder/'source').mkdir();(self.folder/'source/App.jsx').write_text('old');(self.project/'App.jsx').write_text('new')
        self.rec={'id':self.rid,'status':'done','project':str(self.project),'options':{'component':'navbar'},
                  'source':{'url':'https://github.com/me/site','commit':'a'*40,'sub':''},'donor':{'url':'https://github.com/other/donor','commit':'c'*40},
                  'checks':{'outcome':'passed','checks':{'build':{'label':'Builds','pass':True},'kept':{'label':'The rest of the site is kept','pass':True}}},
                  'build':{'ok':True},'browser':{'pass':True},
                  'auto_task':{'donor_file':'src/site-header.tsx','host_file':'src/Navbar.jsx','rendered_in':['src/Home.jsx']},
                  'feedback_loop':{'loop':{'max_rounds':6,'rounds':[{'round':1,'failures':['kept']},{'round':2,'failures':[]}]}}}
    def fake(self,moved=False):
        calls=[]
        class API:
            def __init__(self,token=None):self.token=token
            def repository(self,name,writable=False):return {'id':1,'full_name':name,'default_branch':'main','html_url':'https://github.com/'+name,'private':False}
            def commit(self,repo,ref):return {'sha':('d' if moved else 'a')*40,'commit':{'tree':{'sha':'b'*40}}}
            def license(self,*a):return {'spdx':'MIT','url':'https://github.com/other/donor/LICENSE'}
            def request(self,method,path,data=None):
                calls.append((method,path,data))
                if '/git/trees/' in path:return {'tree':[{'type':'blob','path':'App.jsx','mode':'100644'}]}
                if path.endswith('/git/blobs'):return {'sha':'blob'}
                if path.endswith('/git/trees'):return {'sha':'tree'}
                if path.endswith('/git/commits'):return {'sha':'commit'}
                if '/git/ref/heads/' in path:raise gh.GitHubError('not found',404)
                if path.endswith('/git/refs'):return {'ref':data['ref']}
                if '/pulls?' in path:return []
                if path.endswith('/pulls'):return {'number':2,'html_url':'https://github.com/me/site/pull/2','draft':data['draft'],'state':'open','body':data['body']}
                raise AssertionError((method,path))
        return API(TOKEN),API(),calls
    def test_only_a_fully_passing_run_can_publish(self):
        for change in ({'checks':{'outcome':'partial'}},{'build':{'ok':False}},{'browser':{'pass':True,'skipped':True}},{'status':'error'}):
            client,public,calls=self.fake()
            with self.assertRaises(gh.GitHubError):pub.publish_run(client,public,{**self.rec,**change},self.out)
            self.assertEqual(calls,[])
    def test_draft_pr_on_new_branch_with_what_the_checker_caught(self):
        client,public,calls=self.fake();pr=pub.publish_run(client,public,self.rec,self.out)
        self.assertTrue(pr['draft']);ref=next(d for m,p,d in calls if p.endswith('/git/refs'))
        self.assertTrue(ref['ref'].startswith('refs/heads/fusionedges/navbar-'))
        body=next(d for m,p,d in calls if p.endswith('/pulls'))['body']
        self.assertIn('Round 1: the checker failed `kept`',body);self.assertIn('`src/Navbar.jsx`',body);self.assertIn('Passed: The rest of the site is kept',body)
        self.assertFalse(any(m in ('PATCH','PUT','DELETE') for m,p,d in calls))
        state=(self.folder/'publication.json').read_text();self.assertNotIn(TOKEN,state)
        client2,public2,calls2=self.fake();self.assertEqual(pub.publish_run(client2,public2,self.rec,self.out)['number'],2);self.assertEqual(calls2,[])   # idempotent
    def test_repo_that_moved_since_the_run_is_refused_before_writing(self):
        client,public,calls=self.fake(moved=True)
        with self.assertRaises(gh.GitHubError) as e:pub.publish_run(client,public,self.rec,self.out)
        self.assertEqual(e.exception.status,409);self.assertEqual(calls,[])
    def test_folder_sites_and_runs_outside_output_are_refused(self):
        client,public,calls=self.fake()
        with self.assertRaises(gh.GitHubError):pub.publish_run(client,public,{**self.rec,'source':{'url':'/Users/me/site','commit':''}},self.out)
        with self.assertRaises(gh.GitHubError):pub.publish_run(client,public,{**self.rec,'project':'/tmp/elsewhere/project'},self.out)
        self.assertEqual(calls,[])
    def test_secret_file_in_result_blocks_publication(self):
        (self.project/'.env').write_text('SECRET=abc');client,public,calls=self.fake()
        with self.assertRaises(gh.GitHubError):pub.publish_run(client,public,self.rec,self.out)
        self.assertFalse(any(p.endswith('/git/refs') for m,p,d in calls))

if __name__=='__main__':unittest.main()
