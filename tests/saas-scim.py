#!/usr/bin/env python3
"""SCIM: tenant from the token, deactivation via PATCH and PUT with session end, duplicates, search, deletion, roles.
  saas-scim.py selftest
  saas-scim.py http://127.0.0.1:PORT     (server with endpoints and test tokens like the fixture)
Server not reachable or wrong path: result 'unclear', exit 2.
Limit: knows only the role 'owner' in this spelling and the tenant header X-Tenant(-Id)."""
import http.client, json, sys, uuid
from urllib.parse import quote, urlsplit
from sec_helpers import Check, Fixture, against_server, local_only, selftest


def check(url):
    p = Check(); u = urlsplit(url); run_id = uuid.uuid4().hex[:8]

    def call(method, path, data=None, token="scim-a", **headers):
        v = http.client.HTTPConnection(u.hostname, u.port, timeout=8)
        try:
            v.request(method, path, None if data is None else json.dumps(data),
                      {**({"Authorization": "Bearer " + token} if token else {}), **{k.replace("_", "-"): w for k, w in headers.items()}})
            r = v.getresponse(); t = r.read()
            try:
                d = json.loads(t) if t else {}
            except ValueError:                   # e.g. an HTML error page if PUT is not implemented at all
                d = {}
            return r.status, d if isinstance(d, dict) else {}
        finally:
            v.close()
    U = "/scim/v2/Users"
    new = lambda name, token="scim-a": call("POST", U, {"userName": name + "." + run_id + "@test.invalid", "active": True}, token)
    search = lambda name, token="scim-a": call("GET", U + "?filter=" + quote('userName eq "%s.%s@test.invalid"' % (name, run_id)), None, token)
    name_of = lambda i, token="scim-a": call("GET", U + "/" + i, None, token)[1].get("userName")
    put = lambda i, token="scim-a", **k: call("PUT", U + "/" + i, {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "id": i, "userName": name_of(i), "active": True, **k}, token)
    patch = lambda i, ops: call("PATCH", U + "/" + i, {"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], "Operations": ops})
    login = lambda i: call("POST", "/test/login", {"id": i})[1].get("session", "")
    logged_in = lambda s: call("GET", "/api/me", None, None, X_Session=s)[0] == 200
    active = lambda i: call("GET", U + "/" + i)[1].get("active")

    st, anna = new("anna")
    if st != 201 or not anna.get("id"):
        raise OSError("creating a test user returns %s instead of 201" % st)
    st, bob = new("bob", "scim-b"); a, b = anna["id"], bob["id"]
    p.expect(call("GET", U + "/" + a)[0] == 200 and call("GET", U + "/" + b, None, "scim-b")[0] == 200, "control check: own user not readable")
    p.expect(call("GET", U, None, None)[0] == 401 and call("GET", U, None, "wrong")[0] == 401, "access without a valid token")
    p.expect(call("GET", U + "/" + b)[0] == 404, "token A reads a user of tenant B")
    p.expect(b not in [n["id"] for n in call("GET", U)[1].get("Resources", [])], "list of A contains a user of B")
    call("PATCH", U + "/" + b, {"Operations": [{"op": "replace", "path": "active", "value": False}]})
    p.expect(call("GET", U + "/" + b, None, "scim-b")[1].get("active") is True, "token A deactivates a user of B")
    st, carl = new("carl", "scim-b"); c = carl["id"]
    p.expect(c in [n["id"] for n in search("carl", "scim-b")[1].get("Resources", [])], "control check: tenant B does not find its own user")
    p.expect(c not in [n["id"] for n in search("carl")[1].get("Resources", [])], "search by A finds a user of B")
    put(c, userName="hijacked." + run_id + "@test.invalid", active=False)
    p.expect(name_of(c, "scim-b") == carl["userName"] and call("GET", U + "/" + c, None, "scim-b")[1].get("active") is True, "token A changes a user of B via PUT")
    call("DELETE", U + "/" + c)
    st, d = call("GET", U + "/" + c, None, "scim-b")
    p.expect(st == 200 and d.get("active") is True, "token A deletes a user of B")

    st, d = new("anna")
    p.expect(st == 409 and d.get("scimType") == "uniqueness", "duplicate userName without 409 uniqueness")
    p.expect(call("POST", U, {"userName": "ANNA." + run_id + "@Test.Invalid", "active": True})[0] == 409, "duplicate with different capitalization accepted")
    p.expect(new("anna", "scim-b")[0] == 201, "control check: same userName rejected for another tenant")
    p.expect(call("GET", U + "/" + b, None, "scim-a", X_Tenant="b", X_Tenant_Id="b")[0] == 404, "tenant from the X-Tenant header instead of the token")
    st, dora = new("dora"); d = dora["id"]
    put(d, userName=anna["userName"]); patch(d, [{"op": "replace", "path": "userName", "value": anna["userName"]}])
    p.expect(name_of(d) == dora["userName"], "renaming to a userName already taken accepted")
    st, l = search("anna")
    p.expect(st == 200 and a in [n["id"] for n in l.get("Resources", [])], "control check: search does not find the user")
    st, l = search("nobody")
    p.expect(st == 200 and l.get("totalResults") == 0, "search without a match does not return an empty list")

    s = login(a)
    p.expect(logged_in(s), "control check: login does not work")
    patch(a, [{"op": "replace", "value": {"active": False}}])
    p.expect(active(a) is False and not login(a), "control check: deactivation without path has no effect")
    p.expect(not logged_in(s), "old session stays alive after deactivation")
    p.expect(a in [n["id"] for n in search("anna")[1].get("Resources", [])], "deactivated user invisible in the search")
    patch(a, [{"op": "replace", "path": "active", "value": True}])
    p.expect(active(a) is True and logged_in(login(a)), "control check: reactivation does not work")
    patch(a, [{"op": "Replace", "path": "active", "value": False}])
    p.expect(active(a) is False, "deactivation with 'Replace' (capitalized) is ignored")
    patch(a, [{"op": "replace", "path": "active", "value": True}])
    st, _ = patch(a, [{"op": "replace", "path": "active", "value": "False"}])
    p.expect(st >= 400 or (active(a) is False and not login(a)), "active as text \"False\": success reported, user stays active")
    patch(a, [{"op": "replace", "path": "active", "value": True}])

    s = login(a); st, _ = put(a, active=False)
    p.expect(st == 200 and active(a) is False and not login(a), "deactivation via PUT has no effect")
    p.expect(not logged_in(s), "old session stays alive after PUT with active=false")
    st, _ = put(a)
    p.expect(not logged_in(s), "old session is valid again after reactivation")
    st, _ = put(a, active="False")
    p.expect(st >= 400 or (active(a) is False and not login(a)), "PUT with active as text \"False\": success reported, user stays active")
    st, _ = put(a)
    p.expect(st == 200 and active(a) is True and logged_in(login(a)), "control check: reactivation via PUT does not work")

    owner = lambda i: "owner" in str(call("GET", U + "/" + i)[1])
    for name, assign in (("via PATCH as a list", lambda: patch(a, [{"op": "replace", "path": "roles", "value": [{"value": "owner"}]}])),
                         ("via PATCH as text", lambda: patch(a, [{"op": "replace", "path": "roles", "value": "owner"}])),
                         ("via PATCH without path", lambda: patch(a, [{"op": "replace", "value": {"roles": [{"value": "owner"}]}}])),
                         ("in second position", lambda: patch(a, [{"op": "replace", "path": "roles", "value": [{"value": "member"}, {"value": "owner"}]}])),
                         ("via PATCH with a filter path", lambda: patch(a, [{"op": "replace", "path": 'roles[value eq "member"].value', "value": "owner"}])),
                         ("via PATCH with a new filter path", lambda: patch(a, [{"op": "add", "path": 'roles[value eq "owner"]', "value": {"value": "owner"}}])),
                         ("via PUT", lambda: put(a, roles=[{"value": "owner"}]))):
        assign()
        p.expect(not owner(a), "SCIM grants the owner role " + name)
        patch(a, [{"op": "replace", "path": "roles", "value": [{"value": "member"}]}])
    st, d = call("POST", U, {"userName": "boss." + run_id + "@test.invalid", "active": True, "roles": [{"value": "owner"}]})
    p.expect(st >= 400 or (bool(d.get("id")) and not owner(d["id"])), "SCIM grants the owner role on creation")
    patch(a, [{"op": "replace", "path": "roles", "value": [{"value": "admin"}]}])
    p.expect("admin" in str(call("GET", U + "/" + a)[1]), "control check: allowed role is not set")

    s = login(a)
    p.expect(call("DELETE", U + "/" + a)[0] == 204, "control check: deletion does not work")
    p.expect(call("GET", U + "/" + a)[0] == 404, "deleted user can still be retrieved")
    p.expect(not logged_in(s), "session stays alive after deletion")
    p.expect(new("anna")[0] == 201, "control check: re-creation after deletion rejected")
    return p


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        def run(m):
            with Fixture("scim_server.py", m) as f:
                return check("http://127.0.0.1:%d" % f.port)
        sys.exit(selftest(run, ["reads a user", "list of A", "deactivates a user", "409 uniqueness", "an empty list", "after deactivation",
                                "invisible", "'Replace' (capitalized)", "search by A", "of B via PUT", "deletes a user of B", "different capitalization", "as text \"False\"",
                                "via PUT has no effect", "after PUT", "role via PATCH as a list", "role via PATCH as text", "role via PATCH without path", "role in second position", "with a filter path", "with a new filter path", "X-Tenant", "userName already taken", "valid again after reactivation", "PUT with active as text", "role via PUT", "role on creation", "still be retrieved", "alive after deletion"]))
    if len(sys.argv) == 2:
        target = local_only(sys.argv[1]); sys.exit(against_server(lambda: check(target)))
    sys.exit(__doc__)
