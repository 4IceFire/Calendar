"""Cross-operation display history with real coordinators and fake devices."""
import time

import test_videohub_companion_images as fixture


class MediaRoutingRetentionTests(fixture.CompanionImageTests):
    def settled(self, manager, identity):
        deadline = time.monotonic() + 3
        while manager.active_job() is not None and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertIsNone(manager.active_job())
        job = manager.get_job(identity)
        self.assertEqual(job['status'], 'succeeded', job)
        return job

    def ordinary(self):
        response = self.client.post('/api/media/display', headers=self.headers,
                                    json={'media_id': self.image['id'], 'output': 4})
        self.assertEqual(response.status_code, 202, response.get_json())
        return response.get_json()['job']['id'], self.webui._get_media_routing_manager()

    def batch(self):
        response = self.client.post(self.path, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.get_json())
        identity = response.get_json()['job']['id']
        return identity, self.webui._videohub_image_jobs[identity][2]

    def test_recent_ordinary_job_survives_distinct_batches_without_cross_lookup(self):
        identity, ordinary = self.ordinary()
        expected = self.settled(ordinary, identity)
        job_path = '/api/media/display/' + identity
        self.assertEqual(self.client.get(job_path).status_code, 200)
        batches = []
        for _ in range(2):
            batch_id, manager = self.batch()
            self.settled(manager, batch_id)
            batches.append(manager)
            self.assertIs(self.webui._get_media_routing_manager(), ordinary)
            self.assertEqual(ordinary.get_job(identity), expected)
            self.assertEqual(self.client.get(job_path).get_json()['job']['status'], 'succeeded')
            self.assertEqual(self.client.get('/api/media/display/' + batch_id).status_code, 404)
            with self.assertRaises(KeyError):
                manager.get_job(identity)
            _, token_headers = self.token(scopes=['*'])
            batch_path = f"/api/videohub/presets/{self.preset['id']}/jobs/{batch_id}"
            self.assertEqual(self.other.get(batch_path, headers=token_headers).status_code, 403)
        self.assertIsNot(batches[0], batches[1])
        self.assertIsNot(batches[0], ordinary)
        self.actions.assert_not_called()

    def test_busy_and_active_job_visibility_in_both_directions(self):
        self.media.immediate = False
        identity, ordinary = self.ordinary()
        try:
            deadline = time.monotonic() + 3
            while self.media.callback is None and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertIsNotNone(self.media.callback)
            self.assertEqual(self.client.post(self.path, headers=self.headers).status_code, 409)
        finally:
            self.media.complete()
        self.settled(ordinary, identity)
        self.media.callback = None
        batch_id, batch = self.batch()
        try:
            deadline = time.monotonic() + 3
            while self.media.callback is None and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertIsNotNone(self.media.callback)
            self.assertEqual(self.webui._active_media_job()['id'], batch_id)
            before = len(self.media.calls)
            response = self.client.post('/api/media/display', headers=self.headers,
                                        json={'media_id': self.image['id'], 'output': 4})
            self.assertEqual(response.status_code, 409, response.get_json())
            self.assertEqual(self.client.post(self.path, headers=self.headers).status_code, 409)
            self.assertEqual(len(self.media.calls), before)
        finally:
            self.media.complete()
        self.settled(batch, batch_id)
        self.assertEqual(self.client.get('/api/media/display/' + identity).status_code, 200)

    def test_ordinary_and_batch_histories_keep_their_existing_bounds(self):
        ordinary = self.webui._get_media_routing_manager()
        identities = []
        for _ in range(33):
            self.hub.routing = [1, 2, 3, 4]
            job = ordinary.display(self.image['id'], 4)
            identities.append(job['id'])
            self.settled(ordinary, job['id'])
        with self.assertRaises(KeyError):
            ordinary.get_job(identities[0])
        self.assertEqual(len(ordinary._jobs), 32)
        self.assertEqual(ordinary.get_job(identities[1])['status'], 'succeeded')
        batches = []
        for _ in range(33):
            self.hub.routing = [1, 2, 3, 4]
            identity, manager = self.batch()
            batches.append(identity)
            self.settled(manager, identity)
        self.assertEqual(len(self.webui._videohub_image_jobs), 32)
        self.assertNotIn(batches[0], self.webui._videohub_image_jobs)
        self.assertIn(batches[1], self.webui._videohub_image_jobs)
        self.assertIs(self.webui._get_media_routing_manager(), ordinary)
        self.assertEqual(ordinary.get_job(identities[-1])['status'], 'succeeded')


# Reuse setup, not the unrelated inherited suite.
for _name in dir(fixture.CompanionImageTests):
    if _name.startswith('test_'):
        setattr(MediaRoutingRetentionTests, _name, None)
