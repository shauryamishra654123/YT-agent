import datetime as dt
import sqlite3

SCHEMA = """
create table if not exists topics(
  id integer primary key, topic text, status text default 'queued', source text,
  created text, title text, video_id text, path text, scheduled_at text, error text);
create table if not exists stats(
  video_id text, views int, likes int, comments int, fetched_at text);
create table if not exists replied(comment_id text primary key);
"""


def now():
    return dt.datetime.utcnow().isoformat(timespec="seconds")


class DB:
    def __init__(self, path="state.db"):
        self.c = sqlite3.connect(path)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)

    def add_topic(self, topic, source="manual"):
        if self.c.execute("select 1 from topics where lower(topic)=lower(?)", (topic,)).fetchone():
            return None
        cur = self.c.execute("insert into topics(topic,source,created) values(?,?,?)", (topic, source, now()))
        self.c.commit()
        return cur.lastrowid

    def next_pending(self):
        return self.c.execute(
            "select * from topics where status in ('made','queued') "
            "order by case status when 'made' then 0 else 1 end, id limit 1").fetchone()

    def queued_count(self):
        return self.c.execute("select count(*) from topics where status='queued'").fetchone()[0]

    def update(self, tid, **kw):
        cols = ", ".join(f"{k}=?" for k in kw)
        self.c.execute(f"update topics set {cols} where id=?", (*kw.values(), tid))
        self.c.commit()

    def all_topics(self):
        return self.c.execute("select * from topics order by id").fetchall()

    def last_scheduled(self):
        return self.c.execute("select max(scheduled_at) from topics where scheduled_at is not null").fetchone()[0]

    def save_stats(self, vid, views, likes, comments):
        self.c.execute("insert into stats values(?,?,?,?,?)", (vid, views, likes, comments, now()))
        self.c.commit()

    def performance(self):
        return self.c.execute("""
          select t.topic, t.title, s.views, s.likes, s.comments from topics t
          join stats s on s.video_id=t.video_id
          where s.fetched_at=(select max(fetched_at) from stats where video_id=t.video_id)
          order by s.views desc""").fetchall()

    def replied(self, cid):
        return self.c.execute("select 1 from replied where comment_id=?", (cid,)).fetchone() is not None

    def mark_replied(self, cid):
        self.c.execute("insert or ignore into replied values(?)", (cid,))
        self.c.commit()
