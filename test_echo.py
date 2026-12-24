import unittest
import routes


class Routing(unittest.TestCase):
    def test_only_list_members_are_addressed(self):
        agents = {name: {} for name in ('Atlas', 'Nova', 'D')}
        self.assertEqual(routes.select('Atlas and Nova, hello', agents, 'D'),
                         {'Atlas': 'new', 'Nova': 'new'})

    def test_unicode_lookup_uses_casefold(self):
        agents = {'Kai': {}, 'Atlas': {}}
        self.assertEqual(routes.select('Kai and Kaİ, hello', agents, 'Atlas'), {'Kai': 'new'})
        self.assertEqual(routes.select('Kaİ, hello', agents, 'Atlas'), {'Atlas': 'new'})

    def test_per_recipient_threads(self):
        agents = {"Atlas": {"thread": "main"}, "Nova": {}, "Kai": {}}
        self.assertEqual(routes.select("Hey Atlas and Nova, please ask Kai.", agents, "Kai"),
                         {"Atlas": "main", "Nova": "new"})
        self.assertEqual(routes.select("What did Atlas say?", agents, "Kai", "main"), {"Kai": "main"})
