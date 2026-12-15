import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launcher as app


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = patch.object(app, 'DATA', Path(self.temp.name))
        self.data.start()
        app.STATE.clear()
        app.STATE.update(apps={}, jobs=[])
        self.request = dict(name='demo', repo='https://github.com/taaz/demo', ref='main', container_port=8000, health_path='/health', env={})

    def tearDown(self):
        self.data.stop()
        self.temp.cleanup()

    def test_rejects_repo_injection_and_local_paths(self):
        for repo in ['file:///etc', 'https://github.com/user/repo;touch /tmp/pwn', 'https://github.com.evil.test/u/r', 'https://user:pass@github.com/u/r', 'https://github.com/u/..']:
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                app.validate_request(dict(self.request, repo=repo))

    def test_rejects_invalid_ref_ports_and_health_urls(self):
        for key, value in [('ref', '--upload-pack=bad'), ('ref', '../main'), ('container_port', 0), ('health_path', 'http://example.org'), ('health_path', '//host?query')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                app.validate_request(dict(self.request, **{key: value}))

    def test_compose_protects_persistence_and_literal_environment(self):
        project = dict(self.request, host_port=18001, env={'KEY': '${DO_NOT_EXPAND}'})
        release = dict(id='one', image='test:one')
        app.create_compose(project, release)
        compose = json.loads(app.compose_path(project, release).read_text())
        service = compose['services']['app']
        self.assertEqual(service['environment']['KEY'], '$${DO_NOT_EXPAND}')
        self.assertEqual(compose['volumes']['app-data']['name'], 'tgl-demo-data')
        self.assertEqual(service['labels']['com.centurylinklabs.watchtower.enable'], 'false')
        self.assertNotIn('privileged', service)

    def test_interrupted_operations_are_marked_on_start(self):
        app.atomic_json(app.DATA / 'state.json', {'apps': {}, 'jobs': [{'status': 'running'}]})
        app.init()
        self.assertEqual(app.STATE['jobs'][0]['status'], 'interrupted')

    def test_snapshot_never_returns_environment(self):
        app.STATE['apps']['demo'] = dict(self.request, host_port=18000, current=None, env={'SECRET': 'private'})
        self.assertNotIn('env', app.snapshot()['apps']['demo'])
        self.assertEqual(app.STATE['apps']['demo']['env']['SECRET'], 'private')

    def test_rollback_restores_original_when_previous_is_broken(self):
        current, previous = {'id': 'new', 'commit': 'abc'}, {'id': 'old', 'commit': 'def'}
        project = dict(self.request, current=current, previous=previous)
        job = {'log': ''}
        with patch.object(app, 'compose') as compose, patch.object(app, 'wait_healthy', side_effect=[RuntimeError('broken'), None]):
            with self.assertRaisesRegex(RuntimeError, 'recuperado'):
                app.rollback(project, job)
            self.assertEqual(compose.call_args_list[0].args[1], previous)
            self.assertEqual(compose.call_args_list[1].args[1], current)
            self.assertEqual(project['current'], current)

    def test_failed_update_keeps_previous_release(self):
        previous = {'id': 'existing', 'commit': '123'}
        project = dict(self.request, host_port=18000, current=previous)
        def fake_run(args, job, **kwargs):
            if args[:2] == ['git', 'init']:
                path = Path(args[-1]); path.mkdir(parents=True); (path / 'Dockerfile').write_text('FROM scratch')
            return 'a' * 40
        with patch.object(app, 'run', side_effect=fake_run), patch.object(app, 'compose') as compose, patch.object(app, 'wait_healthy', side_effect=[RuntimeError('bad health'), None]):
            with self.assertRaisesRegex(RuntimeError, 'bad health'):
                app.deploy(project, {'log': ''})
            self.assertEqual(project['current'], previous)
            self.assertEqual(compose.call_args_list[-1].args[1], previous)

    def test_successful_rollback_swaps_releases(self):
        current, previous = {'id': 'new', 'commit': 'abc'}, {'id': 'old', 'commit': 'def'}
        project = dict(self.request, current=current, previous=previous)
        with patch.object(app, 'compose'), patch.object(app, 'wait_healthy'):
            app.rollback(project, {'log': ''})
        self.assertEqual(project['current'], previous)
        self.assertEqual(project['previous'], current)


if __name__ == '__main__':
    unittest.main()
