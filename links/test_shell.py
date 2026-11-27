from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from . import analytics
from .models import Click, Link
from .testutils import PASSWORD, add_clicks, make_link, make_user


def row(name, now, before, people=5, links=1):
    percent = analytics.change_percent(now, before)
    return {
        'name': name, 'clicks': now, 'before': before, 'difference': now - before, 'percent': percent,
        'percent_text': analytics.percent_text(percent), 'people': people, 'links': links,
        'status': analytics._status(now, before, percent),
    }


class SidebarTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.link = make_link(self.user)
        self.client.login(username='sam', password=PASSWORD)

    def test_signed_in_pages_have_the_sidebar_with_every_section(self):
        page = self.client.get(reverse('links:dashboard'))
        self.assertContains(page, 'class="sidebar"')
        for label in ('Overview', 'Links', 'Campaigns', 'Analytics', 'QR codes', 'API &amp; developers', 'Settings'):
            self.assertContains(page, f'>{label}</a>')

    def test_the_current_section_is_marked(self):
        cases = (
            (reverse('links:dashboard'), 'Overview'), (reverse('links:list'), 'Links'),
            (reverse('links:create'), 'Links'), (reverse('links:detail', args=[self.link.pk]), 'Links'),
            (reverse('links:campaigns'), 'Campaigns'), (reverse('links:analytics'), 'Analytics'),
            (reverse('links:qrcodes'), 'QR codes'), (reverse('accounts:api-keys'), 'API &amp; developers'),
            (reverse('accounts:settings'), 'Settings'), (reverse('accounts:password-change'), 'Settings'),
        )
        for url, label in cases:
            with self.subTest(url=url):
                html = self.client.get(url).content.decode()
                self.assertEqual(html.count('aria-current="page"'), 1)
                self.assertRegex(html, rf'aria-current="page">{label}</a>')

    def test_visitors_see_no_sidebar(self):
        self.client.logout()
        for name in ('home', 'links:demo'):
            with self.subTest(name=name):
                self.assertNotContains(self.client.get(reverse(name)), 'class="sidebar"')


class OverviewTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.login(username='sam', password=PASSWORD)

    def test_counts_only_live_links_as_active(self):
        make_link(self.user)
        make_link(self.user, is_active=False)
        make_link(self.user, expires_at=timezone.now() - timedelta(days=1))
        make_link(self.user, expires_at=timezone.now() + timedelta(days=1))
        page = self.client.get(reverse('links:dashboard'))
        self.assertEqual(page.context['active_links'], 2)
        self.assertEqual(page.context['link_count'], 4)
        self.assertContains(page, '4 in total, the rest are paused or expired')

    def test_all_links_live_message(self):
        make_link(self.user)
        self.assertContains(self.client.get(reverse('links:dashboard')), 'All 1 link live')

    def test_trend_and_recent_activity(self):
        link = make_link(self.user, title='Spring flyer')
        add_clicks(link, 6, days_ago=1, referrer='facebook.com')
        add_clicks(link, 3, days_ago=9)
        add_clicks(link, 30, device=Click.DEVICE_BOT, days_ago=0)
        add_clicks(make_link(make_user('other'), title='Stranger link'), 5, days_ago=0)
        page = self.client.get(reverse('links:dashboard'), {'days': '7'})
        self.assertEqual(page.context['trend']['percent'], 100)
        self.assertContains(page, 'Recent activity')
        self.assertContains(page, 'facebook.com')
        self.assertNotContains(page, 'Stranger link')
        self.assertEqual(len(page.context['recent_clicks']), 8)
        self.assertTrue(all(c.device != Click.DEVICE_BOT for c in page.context['recent_clicks']))

    def test_breakdowns_moved_to_the_analytics_page(self):
        add_clicks(make_link(self.user), 3, referrer='facebook.com')
        self.assertNotContains(self.client.get(reverse('links:dashboard')), 'Where visitors came from')


class AnalyticsPageTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.login(username='sam', password=PASSWORD)

    def test_empty_state(self):
        self.assertContains(self.client.get(reverse('links:analytics')), 'Nothing to analyse yet')

    def test_shows_only_my_referrers_devices_and_campaigns(self):
        add_clicks(make_link(self.user, utm_campaign='mine'), 4, referrer='facebook.com', device=Click.DEVICE_MOBILE, days_ago=1)
        add_clicks(make_link(make_user('other'), utm_campaign='theirs'), 9, referrer='evil.example', days_ago=1)
        page = self.client.get(reverse('links:analytics'))
        for text in ('Where visitors came from', 'facebook.com', 'Devices', 'mine'):
            self.assertContains(page, text)
        self.assertNotContains(page, 'evil.example')
        self.assertNotContains(page, 'theirs')
        self.assertContains(page, 'cannot show countries')

    def test_period_and_bad_input(self):
        make_link(self.user)
        self.assertEqual(self.client.get(reverse('links:analytics'), {'days': '90'}).context['days'], 90)
        self.assertEqual(self.client.get(reverse('links:analytics'), {'days': 'x'}).status_code, 200)


class QrCodesPageTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.login(username='sam', password=PASSWORD)

    def test_empty_state(self):
        self.assertContains(self.client.get(reverse('links:qrcodes')), 'No links yet')

    def test_lists_my_links_with_qr_images_and_downloads(self):
        mine = make_link(self.user, title='Poster')
        make_link(make_user('other'), title='Stranger poster')
        page = self.client.get(reverse('links:qrcodes'))
        self.assertContains(page, 'Poster')
        self.assertContains(page, reverse('links:qr', args=[mine.pk]))
        self.assertContains(page, '?download=1')
        self.assertNotContains(page, 'Stranger poster')

    def test_paginates_twelve_at_a_time(self):
        for number in range(13):
            make_link(self.user, title=f'Link {number}')
        first = self.client.get(reverse('links:qrcodes'))
        self.assertEqual(len(first.context['page'].object_list), 12)
        self.assertContains(first, 'Page 1 of 2')
        second = self.client.get(reverse('links:qrcodes'), {'page': 2})
        self.assertEqual(len(second.context['page'].object_list), 1)
        self.assertEqual(self.client.get(reverse('links:qrcodes'), {'page': 'junk'}).status_code, 200)


class SettingsPageTests(TestCase):
    def test_requires_login_and_lists_the_options(self):
        self.assertEqual(self.client.get(reverse('accounts:settings')).status_code, 302)
        make_user()
        self.client.login(username='sam', password=PASSWORD)
        page = self.client.get(reverse('accounts:settings'))
        for target in (reverse('accounts:password-change'), reverse('links:export'),
                       reverse('links:campaigns-export'), reverse('accounts:api-keys'), reverse('accounts:logout')):
            self.assertContains(page, target)
        self.assertContains(page, 'sam@example.com')


class LinkReadyTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.login(username='sam', password=PASSWORD)

    def test_a_new_link_opens_on_the_ready_to_share_screen(self):
        response = self.client.post(reverse('links:create'), {
            'destination_url': 'https://example.org/offer', 'title': 'Offer', 'is_active': 'on',
        })
        link = Link.objects.get()
        self.assertRedirects(response, reverse('links:detail', args=[link.pk]) + '?new=1', fetch_redirect_response=False)
        page = self.client.get(reverse('links:detail', args=[link.pk]) + '?new=1')
        self.assertContains(page, 'Your link is ready to share')
        self.assertContains(page, reverse('links:qr', args=[link.pk]))
        self.assertNotContains(page, 'qr-card')

    def test_the_normal_detail_page_has_the_small_qr_card(self):
        link = make_link(self.user)
        page = self.client.get(reverse('links:detail', args=[link.pk]))
        self.assertContains(page, 'qr-card')
        self.assertNotContains(page, 'Your link is ready to share')

    def test_form_mentions_the_qr_code_only_when_creating(self):
        self.assertContains(self.client.get(reverse('links:create')), 'you get its QR code straight away')
        link = make_link(self.user)
        self.assertNotContains(self.client.get(reverse('links:edit', args=[link.pk])), 'you get its QR code')


class RecommendationTests(SimpleTestCase):
    def test_invest_in_the_campaign_that_grew_most(self):
        report = [row('small-win', 12, 6), row('big-win', 60, 20, people=44, links=3)]
        items = analytics.recommendations(report, 7)
        self.assertEqual(items[0]['kind'], 'invest')
        self.assertIn('big-win', items[0]['text'])
        self.assertIn('44 different visitors', items[0]['text'])
        self.assertIn('3 links', items[0]['text'])

    def test_growth_from_a_tiny_base_is_not_recommended(self):
        for report in ([row('tiny', 9, 3)], [row('few-clicks', 8, 5)]):
            self.assertEqual(analytics.recommendations(report, 7)[0]['kind'], 'wait')

    def test_review_the_campaign_that_lost_the_most(self):
        report = [row('bad', 4, 40), row('worse-percent-less-clicks', 0, 6), row('fine', 50, 50)]
        items = analytics.recommendations(report, 7)
        self.assertEqual([i['kind'] for i in items], ['review'])
        self.assertIn('bad', items[0]['text'])
        self.assertIn('36 clicks', items[0]['text'])

    def test_new_campaign_with_real_traffic_is_watched_not_judged(self):
        items = analytics.recommendations([row('launch', 25, 0)], 30)
        self.assertEqual(items[0]['kind'], 'watch')
        self.assertIn('another 30 days', items[0]['text'])

    def test_singular_wording(self):
        text = analytics.recommendations([row('solo', 20, 10, people=1, links=1)], 7)[0]['text']
        self.assertIn('1 different visitor came', text)
        self.assertIn('1 link.', text)

    def test_nothing_to_compare(self):
        self.assertEqual(analytics.recommendations([], 7)[0]['kind'], 'wait')
        self.assertIn('at least 5 clicks', analytics.recommendations([], 7)[0]['text'])


class RecommendationPageTests(TestCase):
    def test_campaign_page_and_demo_show_the_hint_with_its_caveat(self):
        user = make_user()
        link = make_link(user, utm_campaign='winner')
        add_clicks(link, 30, days_ago=1, visitors=20)
        add_clicks(link, 10, days_ago=9)
        self.client.login(username='sam', password=PASSWORD)
        page = self.client.get(reverse('links:campaigns'), {'days': '7'})
        self.assertContains(page, 'Where to put your effort')
        self.assertContains(page, 'Put more into winner')
        self.assertContains(page, 'sees clicks, not sales')
        self.client.logout()
        demo = self.client.get(reverse('links:demo'))
        self.assertContains(demo, 'Put more into diwali-sale')
        self.assertContains(demo, 'Check google-search-ads before spending more')
