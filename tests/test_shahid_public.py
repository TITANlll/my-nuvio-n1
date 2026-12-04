import unittest

from shahid_public import card, load


class ShahidPublicTests(unittest.TestCase):
    def test_channel_uses_official_link_and_stable_id(self):
        item = {'id': 123, 'title': 'قناة', 'productSubType': 'LIVE_CHANNEL',
                'productUrl': {'url': 'https://shahid.mbc.net/ar/livestream/قناة/livechannel-123'}}
        channel = card(item, 'tv', False)
        self.assertEqual(channel['behaviorHints']['defaultVideoId'], 'n1shahid-123')
        self.assertIn('%D9', channel['_official_url'])
        item['productUrl']['url'] = 'https://example.com/ar/livestream/x/livechannel-123'
        self.assertIsNone(card(item, 'tv', False))

    def test_generic_vip_is_insufficient_for_exclusivity(self):
        item = {'id': 44, 'title': 'عمل', 'dialect': {'title': 'مصري'},
                'productUrl': {'url': 'https://shahid.mbc.net/ar/series/show/series-44'},
                'channels': [{'title': 'Shahid'}]}
        self.assertIsNone(card(item, 'series', False))
        item['channels'][0]['title'] = 'Shahid Originals'
        self.assertIsNotNone(card(item, 'series', False))
        item['dialect']['title'] = 'مدبلج إلى السورية'
        self.assertIsNone(card(item, 'series', True))

    def test_empty_page_cannot_replace_active_collection(self):
        with self.assertRaises(ValueError):
            load(lambda *args, **kwargs: b'{"carousels":[]}')
