import unittest
from unittest import mock

import add_etsy_customers as a


class Plan(unittest.TestCase):
    def run_plan(self, buyers, existing=(), owned=()):
        with mock.patch.object(a, "orders_with_customer", return_value=set(owned)):
            return a.plan(buyers, set(existing))

    def test_who_is_added(self):
        buyers = {"1": {"email": "a@x.co.uk", "orders": ["10"]}, "2": {"orders": []},
                  "3": {"email": "etsy-123@placeholder.orderbridge.app", "orders": []},
                  "4": {"email": "known@x.com", "orders": []}, "5": {"email": "b@x.com", "orders": ["50"]}}
        todo, left, _ = self.run_plan(buyers, existing={"known@x.com"}, owned={"50"})
        self.assertEqual([uid for uid, _ in todo], ["1"])
        self.assertEqual(left, {"no email": 1, "not a real email": 1, "already in Shopify by email": 1,
                                "same surname and postcode as a customer with another email": 0,
                                "already has an imported order": 1})

    def test_same_surname_and_postcode_is_a_probable_duplicate(self):
        buyers = {"1": {"email": "new@x.com", "name": "Ann Smith", "zip": "BH1 1AA", "orders": []},
                  "2": {"email": "other@x.com", "name": "Bob Jones", "zip": "BH1 1AB", "orders": []}}
        with mock.patch.object(a, "orders_with_customer", return_value=set()):
            todo, left, probable = a.plan(buyers, set(), {("smith", "BH11AA"): ["old@x.com"]})
        self.assertEqual([uid for uid, _ in todo], ["2"])
        self.assertEqual(len(probable), 1)


class Input(unittest.TestCase):
    def test_customer_input(self):
        b = {"email": "a@x.com", "name": "Ann Marie Smith", "a1": "1 High St", "a2": "", "city": "Poole",
             "zip": "BH1 1AA", "country": "GB"}
        data = a.customer_input(b)
        self.assertEqual((data["firstName"], data["lastName"]), ("Ann", "Marie Smith"))
        self.assertEqual(data["tags"], ["Etsy customer"])
        self.assertEqual(data["emailMarketingConsent"], {"marketingState": "NOT_SUBSCRIBED"})
        self.assertEqual(data["addresses"][0]["countryCode"], "GB")
        self.assertNotIn("addresses", a.customer_input(b, with_address=False))

    def test_retries_without_address(self):
        replies = [{"customerCreate": {"customer": None, "userErrors": [{"message": "Address is invalid"}]}},
                   {"customerCreate": {"customer": {"id": "gid://shopify/Customer/1"}, "userErrors": []}}]
        with mock.patch.object(a.sync, "shopify_graphql", side_effect=replies):
            cid, note = a.create({"email": "a@x.com", "name": "Ann Lee", "a1": "1 High St", "zip": "ZZ"})
        self.assertEqual((cid, note), ("gid://shopify/Customer/1", "added without the address"))


if __name__ == "__main__":
    unittest.main()
