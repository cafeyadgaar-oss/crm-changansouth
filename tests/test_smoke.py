"""End-to-end smoke test. Run:  python -m pytest -q   (or  python tests/test_smoke.py)"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from crm.app import create_app  # noqa: E402


def csrf(html):
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def login(c, user, pw):
    html = c.get("/login").get_data(as_text=True)
    return c.post("/login", data={"username": user, "password": pw, "_csrf": csrf(html)}, follow_redirects=True)


def post(c, url, data, page=None):
    html = c.get(page or url).get_data(as_text=True)
    data = dict(data, _csrf=csrf(html))
    return c.post(url, data=data, follow_redirects=True)


def test_everything():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATABASE": os.path.join(tmp, "t.db"), "TESTING": True})
    c = app.test_client()

    # first login forces password change
    r = login(c, "admin", "admin123")
    assert "set a new password" in r.get_data(as_text=True)
    r = post(c, "/password", {"current": "admin123", "new": "secret99", "new2": "secret99"})
    assert "Password changed" in r.get_data(as_text=True)

    # CSRF is enforced
    assert c.post("/leads/new", data={"customer_name": "X"}).status_code == 400

    # create an agent
    r = post(c, "/admin/users", {"full_name": "Safia", "username": "safia", "role": "agent", "password": "temp123",
                                 "active": "1"})
    assert "created" in r.get_data(as_text=True)

    lead = {"customer_type": "Individual", "phone1": "92 300 1234567", "customer_name": "ali khan",
            "city": "Karachi", "vehicle": "Deepal S05", "stage": "Open", "temperature": "Hot",
            "sources": ["Board Call", "Black Hound"], "first_note": "Asked about price", "assigned_to": "2"}
    r = post(c, "/leads/new", lead)
    body = r.get_data(as_text=True)
    assert "Lead saved" in body and "ALI KHAN" in body and "03001234567" in body

    # duplicate phone is caught, then allowed with confirmation
    r = post(c, "/leads/new", lead)
    assert "already exists" in r.get_data(as_text=True)
    r = post(c, "/leads/new", dict(lead, confirm_dup="1"))
    assert "Lead saved" in r.get_data(as_text=True)
    assert c.get("/leads/check-phone?phone=03001234567").get_json()

    # validation
    r = post(c, "/leads/new", dict(lead, phone1="123", confirm_dup="1"), page="/leads/new")
    assert "should look like" in r.get_data(as_text=True)

    # follow-up + lost needs reason
    r = post(c, "/leads/1/followup", {"note": "Will visit Monday", "stage": "In Process", "temperature": "Hot",
                                      "next_followup": "2030-01-01"}, page="/leads/1")
    assert "Follow-up saved" in r.get_data(as_text=True)
    r = post(c, "/leads/2/followup", {"note": "Bought other car", "stage": "Lost"}, page="/leads/2")
    assert "lost reason" in r.get_data(as_text=True)

    # booking from lead marks lead matured
    r = post(c, "/bookings/new?lead_id=1", {"customer_name": "ALI KHAN", "booking_date": "2026-12-01",
                                            "vehicle": "Deepal S05", "payment_mode": "Bank Financing",
                                            "status": "Unreleased", "price": "8,999,000", "salesperson_id": "2"},
             page="/bookings/new?lead_id=1")
    assert "PBO saved" in r.get_data(as_text=True)
    assert "Matured" in c.get("/leads/1").get_data(as_text=True)
    r = post(c, "/bookings/1", {"customer_name": "ALI KHAN", "booking_date": "2026-12-01", "vehicle": "Deepal S05",
                                "status": "Unreleased", "delivery_date": "2026-12-05", "salesperson_id": "2"})
    assert "Only a Released PBO" in r.get_data(as_text=True)
    r = post(c, "/bookings/1", {"customer_name": "ALI KHAN", "booking_date": "2026-12-01", "vehicle": "Deepal S05",
                                "payment_mode": "Bank Financing", "status": "Released", "invoice_no": "INV-1",
                                "invoice_date": "2026-12-03", "delivery_date": "2026-12-05", "salesperson_id": "2"})
    assert "PBO updated" in r.get_data(as_text=True)

    # targets + dashboard
    post(c, "/targets", {"year": "2026", "month": "12", "t_Deepal S05": "5"}, page="/targets?year=2026&month=12")
    d = c.get("/?year=2026&month=12").get_data(as_text=True)
    assert "DEEPAL S05" in d and "Total PBO" in d

    # every page renders
    for url in ["/", "/leads", "/leads?q=0300", "/leads?fu=overdue", "/leads/new", "/leads/1", "/leads/1/edit",
                "/followups", "/bookings", "/bookings/new", "/bookings/1", "/deliveries", "/reports",
                "/reports?tab=agent", "/reports?tab=vehicle", "/reports?tab=lost", "/reports?tab=matrix",
                "/targets", "/admin/users", "/admin/lists", "/admin/lists?cat=source", "/admin/activity"]:
        assert c.get(url).status_code == 200, url
    for url in ["/leads/export", "/reports/export"]:
        r = c.get(url)
        assert r.status_code == 200 and r.data[:2] == b"PK", url

    # bulk status update on all matching
    r = post(c, "/leads/assign", {"all_matching": "1", "filter_qs": "stage=Open", "set_stage": "Lost"},
             page="/leads")
    assert "lead(s) updated" in r.get_data(as_text=True)

    # agent: sees only own leads, no admin pages
    c.get("/logout")
    login(c, "safia", "temp123")
    post(c, "/password", {"current": "temp123", "new": "safia99", "new2": "safia99"})
    assert c.get("/admin/users").status_code == 403
    assert c.get("/targets").status_code == 403
    a = post(c, "/admin/users", {"full_name": "x"}, page="/leads")
    assert a.status_code == 403
    c.get("/logout")
    login(c, "admin", "secret99")
    post(c, "/leads/new", dict(lead, phone1="03111111111", customer_name="other", assigned_to="1"))
    c.get("/logout")
    login(c, "safia", "safia99")
    html = c.get("/leads").get_data(as_text=True)
    assert "ALI KHAN" in html and "OTHER" not in html
    assert c.get("/leads/3").status_code == 403


if __name__ == "__main__":
    test_everything()
    print("all good")
