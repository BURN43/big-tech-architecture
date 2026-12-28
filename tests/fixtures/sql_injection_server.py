"""Small shop with a real SQL engine (SQLite in memory). Usage: sql_injection_server.py bad|good PORT
GET  /products?q=TEXT           search by name (LIKE)
GET  /products?sort=COL&dir=DIR list with a dynamic ORDER BY
GET  /item?id=N                 numeric filter, through the raw escape of a mini ORM
POST /profile {"city": TEXT}    stores a value (always with a bound parameter)
GET  /neighbors                 uses the STORED value in a second query (second order)
GET  /role                      rights of the database user, in the form of `sql-injection.py role-sql`
All data is invented."""
import json, sqlite3, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

GOOD = sys.argv[1] == "good"
LOCK = threading.Lock()
DB = sqlite3.connect(":memory:", check_same_thread=False)
DB.executescript("""
create table product(id integer primary key, name text, price int);
insert into product values (1,'red lamp',30),(2,'blue lamp',10),(3,'chair',20),(4,'O''Neil table',40);
create table person(name text, city text);
insert into person values ('Ada','Bern'),('Bo','Bern'),('Cy','Oslo');
create table profile(id int primary key, city text);
insert into profile values (1,'Bern');
""")
SORT = {"price": "price", "name": "name"}            # request value -> fixed SQL text owned by the app
DIR = {"asc": "ASC", "desc": "DESC"}


class Orm:
    """Like many ORMs: a safe way with bound values and a raw way that takes finished text."""
    def sql(self, text, *values):
        return DB.execute(text, values).fetchall()

    def raw(self, text):
        return DB.execute(text).fetchall()


ORM = Orm()


def products(p):
    if "sort" in p:
        if GOOD:
            if p["sort"] not in SORT or p.get("dir", "asc") not in DIR:
                raise KeyError("sort")
            return ORM.sql("select id,name,price from product order by %s %s" % (SORT[p["sort"]], DIR[p.get("dir", "asc")]))
        return ORM.raw("select id,name,price from product order by %s %s" % (p["sort"], p.get("dir", "asc")))
    q = p.get("q", "")
    if GOOD:
        return ORM.sql("select id,name,price from product where name like ?", "%" + q + "%")
    return ORM.raw("select id,name,price from product where name like '%" + q + "%'")


def item(p):
    if GOOD:
        return ORM.sql("select id,name,price from product where id = ?", int(p["id"]))
    return ORM.raw("select id,name,price from product where id = " + p["id"])


def neighbors(_):
    city = ORM.sql("select city from profile where id = 1")[0][0]
    if GOOD:
        return ORM.sql("select name from person where city = ?", city)
    return ORM.raw("select name from person where city = '%s'" % city)    # gap: "it comes from our own database"


ROLE = {"superuser": "f", "createrole": "f", "createdb": "f", "replication": "f", "bypassrls": "f",
        "server_files_or_programs": "f", "owned_tables": "0", "create_in_public": "f"}
if not GOOD:
    ROLE.update(superuser="t", bypassrls="t", owned_tables="12", create_in_public="t")


class App(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, code, text, kind="application/json"):
        d = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(d)))
        self.end_headers(); self.wfile.write(d)

    def do_GET(self):
        u = urlsplit(self.path)
        p = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        if u.path == "/role":
            return self.reply(200, "".join("%s|%s\n" % x for x in ROLE.items()), "text/plain")
        way = {"/products": products, "/item": item, "/neighbors": neighbors}.get(u.path)
        if not way:
            return self.reply(404, "{}")
        try:
            with LOCK:
                rows = way(p)
        except (KeyError, ValueError):
            return self.reply(400, '{"error": "invalid parameter"}')
        except sqlite3.Error as e:                   # bad: internals go to the client
            return self.reply(500, '{"error": "internal"}' if GOOD else json.dumps({"error": "sqlite3.OperationalError: %s" % e}))
        self.reply(200, json.dumps({"input": p, "rows": rows}))      # both modes echo the input

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if self.path != "/profile":
            return self.reply(404, "{}")
        with LOCK:
            DB.execute("update profile set city = ? where id = 1", (str(d["city"]),))
        self.reply(200, "{}")


class Server(ThreadingHTTPServer):
    def server_bind(self):                           # without the slow reverse DNS lookup of HTTPServer
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    S = Server(("127.0.0.1", int(sys.argv[2])), App); S.daemon_threads = True
    threading.Thread(target=S.serve_forever, daemon=True).start()
    print("READY", S.server_port, flush=True)
    sys.stdin.read()
