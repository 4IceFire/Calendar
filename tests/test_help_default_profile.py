import unittest
from help_relay import verify_upstream_route

class DefaultProfileContractTests(unittest.TestCase):
    def test_native_cli_default_profile_is_accepted_but_other_profiles_are_rejected(self):
        route = dict(deliver='discord', deliver_only=True, signature='generic',
                     deliver_extra={'chat_id':'1554430063393640518'}, prompt='{message}', profile='default')
        verify_upstream_route(route, 'discord')
        for profile in ('coder', 'other', ['default'], True):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                verify_upstream_route(dict(route,profile=profile), 'discord')

if __name__ == '__main__':
    unittest.main()
