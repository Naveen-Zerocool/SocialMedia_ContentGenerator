from django.contrib.auth import get_user_model
from django.test import TestCase


class AuthTests(TestCase):
    def test_home_requires_login(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/login/", resp["Location"])

    def test_login_page_renders(self):
        resp = self.client.get("/accounts/login/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Sign in")

    def test_home_after_login(self):
        get_user_model().objects.create_user("u", password="pw-12345-long")
        self.client.login(username="u", password="pw-12345-long")
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_media_requires_login(self):
        resp = self.client.get("/media/anything.jpg")
        self.assertEqual(resp.status_code, 302)
