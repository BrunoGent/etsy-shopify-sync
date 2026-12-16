"""Add past Etsy buyers to Shopify as customers (only those whose email address is known).

Etsy's API never gives out buyer emails, so only buyers whose email was captured (email_collector, stored in
orders.db) can be added: Shopify will not make a customer without an email or phone number.

    python add_etsy_customers.py                       # rehearsal: counts and lists, changes nothing
    python add_etsy_customers.py --apply --limit 1     # really add ONE customer, then look at it in Shopify
    python add_etsy_customers.py --apply               # add them all

Each customer gets: name, email, the address of their latest Etsy order, the tag "Etsy customer", and
email marketing "not subscribed" (so review apps and newsletters never write to them without consent).

Safeguards (anything that does not pass is counted and left alone):
  * The email must look real: no placeholder or example addresses.
  * Already a Shopify customer with that email: skipped.
  * Any of the buyer's imported orders already has a Shopify customer: skipped (an OrderBridge placeholder
    record is for replace_placeholder_emails.py, a split record for merge_duplicate_customers.py).
    Shopify only lets the app see orders from the last 60 days, so older ones cannot be checked this way.
  * A Shopify customer with the same surname and postcode but another email: skipped as a probable duplicate
    (listed in the rehearsal for you to look at by hand).
  * Cancelled orders are ignored. Safe to run again: added customers are found by email and skipped.
  * Every customer added is logged to logs/etsy_customers_added_<time>.json (Shopify ids only, no emails).
To undo: filter Customers in Shopify by the tag "Etsy customer" (customers with no orders) and delete them.
Needs the app permissions read_customers and write_customers (already granted).
"""
import argparse
import json
import os
import re
import time
from datetime import datetime

import sync

TAG = "Etsy customer"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
FAKE_RE = re.compile(r"@(placeholder\.|example\.)|^etsy[_-]\d+@", re.I)
BATCH = 100

CUSTOMERS_QUERY = """
query($cursor: String) {
  customers(first: 250, after: $cursor) {
    nodes { lastName defaultEmailAddress { emailAddress } defaultAddress { zip } }
    pageInfo { hasNextPage endCursor }
  }
}"""
ORDER_QUERY = """
query($ids: [ID!]!) { nodes(ids: $ids) { ... on Order { id customer { id } } } }"""
CREATE_MUTATION = """
mutation($input: CustomerInput!) {
  customerCreate(input: $input) {
    customer { id }
    userErrors { field message }
  }
}"""


def load_buyers():
    """{buyer id: {...}} from orders.db: latest known email, name and address, imported Shopify order ids."""
    rows = sync._db_query("""
        SELECT s.buyer_user_id, s.etsy_receipt_id, s.order_date, s.buyer_name, s.address_line1, s.address_line2, s.city,
               s.postcode, s.country, s.shopify_order_id,
               COALESCE(NULLIF(s.buyer_email, ''), (SELECT e.email FROM etsy_emails e WHERE e.receipt_id = s.etsy_receipt_id
                                                     AND COALESCE(e.email, '') <> '' ORDER BY e.updated_at DESC LIMIT 1))
        FROM synced_orders s
        WHERE COALESCE(s.status, '') NOT LIKE 'CANCEL%' AND COALESCE(s.buyer_user_id, '') <> ''
        ORDER BY s.order_date""")
    buyers = {}
    for uid, _receipt, _date, name, a1, a2, city, zip_, country, shop_id, email in rows:     # oldest first: later rows win
        b = buyers.setdefault(str(uid), {"orders": []})
        if shop_id and str(shop_id).isdigit():
            b["orders"].append(str(shop_id))
        if email and "@" in email:
            b["email"] = email.strip().lower()
        if name:
            b.update(name=name, a1=a1 or "", a2=a2 or "", city=city or "", zip=zip_ or "", country=country or "")
    return buyers


def norm_zip(z):
    return "".join(str(z or "").split()).upper()


def shopify_customers():
    """-> (set of emails, {(surname, postcode): [emails]}) of every Shopify customer."""
    seen, by_place, cursor = set(), {}, None
    for _ in range(400):                                          # up to 100,000 customers
        page = sync.shopify_graphql(CUSTOMERS_QUERY, {"cursor": cursor})["customers"]
        for node in page["nodes"]:
            addr = ((node.get("defaultEmailAddress") or {}).get("emailAddress") or "").strip().lower()
            if addr:
                seen.add(addr)
            place = ((node.get("lastName") or "").strip().lower(), norm_zip((node.get("defaultAddress") or {}).get("zip")))
            if place[0] and place[1]:
                by_place.setdefault(place, []).append(addr)
        if not page["pageInfo"]["hasNextPage"]:
            return seen, by_place
        cursor = page["pageInfo"]["endCursor"]
    raise Exception("More customers than expected: stopping rather than guessing.")


def orders_with_customer(order_ids):
    """The imported order ids that already belong to a Shopify customer."""
    out = set()
    for i in range(0, len(order_ids), BATCH):
        data = sync.shopify_graphql(ORDER_QUERY, {"ids": [f"gid://shopify/Order/{x}" for x in order_ids[i:i + BATCH]]})
        for node in data.get("nodes") or []:
            if node and node.get("customer"):
                out.add(node["id"].rsplit("/", 1)[1])
    return out


def plan(buyers, existing, by_place=None):
    """-> (to add [(buyer id, record)], counts of the ones left alone, probable duplicates [record])."""
    left = {"no email": 0, "not a real email": 0, "already in Shopify by email": 0,
            "same surname and postcode as a customer with another email": 0, "already has an imported order": 0}
    probable = []
    candidates = []
    for uid, b in buyers.items():
        email = b.get("email")
        if not email:
            left["no email"] += 1
        elif not EMAIL_RE.match(email) or FAKE_RE.search(email):
            left["not a real email"] += 1
        elif email in existing:
            left["already in Shopify by email"] += 1
        elif by_place and (split_name(b.get("name"))[1].split(" ")[-1].lower() if split_name(b.get("name"))[1] else "",
                           norm_zip(b.get("zip"))) in by_place:
            left["same surname and postcode as a customer with another email"] += 1
            probable.append(b)
        else:
            candidates.append((uid, b))
    probe = sorted({o for _, b in candidates for o in b["orders"]})
    owned = orders_with_customer(probe) if probe else set()
    todo = []
    for uid, b in candidates:
        if any(o in owned for o in b["orders"]):
            left["already has an imported order"] += 1
        else:
            todo.append((uid, b))
    return todo, left, probable


def split_name(full):
    parts = sync.strip_emojis(full or "").split()
    return (parts[0] if parts else ""), " ".join(parts[1:])


def customer_input(b, with_address=True):
    first, last = split_name(b.get("name"))
    data = {"email": b["email"], "firstName": first, "lastName": last, "tags": [TAG],
            "emailMarketingConsent": {"marketingState": "NOT_SUBSCRIBED"}}
    if with_address and b.get("a1") and b.get("zip"):
        data["addresses"] = [{"firstName": first, "lastName": last, "address1": sync.strip_emojis(b["a1"]),
                              "address2": sync.strip_emojis(b.get("a2", "")), "city": sync.strip_emojis(b.get("city", "")),
                              "zip": b["zip"], "countryCode": (b.get("country") or sync.HOME_COUNTRY).upper()}]
    return data


def create(b):
    """-> (customer id or None, message). Retries once without the address if Shopify rejects the address."""
    for with_address in (True, False):
        res = sync.shopify_graphql(CREATE_MUTATION, {"input": customer_input(b, with_address)})["customerCreate"]
        if res.get("customer"):
            return res["customer"]["id"], "" if with_address else "added without the address"
        errors = "; ".join(e["message"] for e in res.get("userErrors") or [])
        if with_address and "address" in errors.lower():
            continue
        return None, errors
    return None, "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Add past Etsy buyers with a known email to Shopify as customers.")
    ap.add_argument("--apply", action="store_true", help="really add them (default: rehearsal)")
    ap.add_argument("--limit", type=int, default=None, help="stop after adding this many")
    args = ap.parse_args(argv)

    sync.init_db()
    buyers = load_buyers()
    print(f"{len(buyers)} Etsy buyers in the order record.")
    print("Reading the Shopify customers...")
    existing, by_place = shopify_customers()
    todo, left, probable = plan(buyers, existing, by_place)
    print(f"\nCan be added: {len(todo)} buyers (a known email, not yet a customer).")
    for reason, n in left.items():
        print(f"  left alone, {reason}: {n}")
    if not args.apply:
        if probable:
            print("\nProbably already customers under another email (look at these by hand):")
            for b in probable[:10]:
                print(f"  {b.get('name', '?')}, {b.get('city', '')}")
            if len(probable) > 10:
                print(f"  ... and {len(probable) - 10} more")
        print("\nExamples of the ones to add (name, town; no emails shown):")
        for _, b in todo[:8]:
            print(f"  {b.get('name', '?')}, {b.get('city', '')}")
        print("\nRehearsal only: nothing was changed. To add one first: python add_etsy_customers.py --apply --limit 1")
        return 0

    todo = todo[:args.limit] if args.limit else todo
    added, failed, log = 0, [], []
    for n, (uid, b) in enumerate(todo, 1):
        cid, note = create(b)
        who = f"{b.get('name')}, {b.get('city', '')}".rstrip(", ")
        if cid:
            added += 1
            log.append({"buyer_id": uid, "shopify_customer": cid, "note": note})
            print(f"  {n}/{len(todo)} added {who}" + (f" ({note})" if note else ""), flush=True)
        else:
            failed.append((b.get("name"), note))
            print(f"  {n}/{len(todo)} FAILED {who}: {note}", flush=True)
        time.sleep(0.25)
    os.makedirs("logs", exist_ok=True)
    path = os.path.join("logs", f"etsy_customers_added_{datetime.now():%Y%m%d_%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(log, fh, indent=1)
    print(f"\nAdded {added}; failed {len(failed)}. Log of Shopify ids: {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
