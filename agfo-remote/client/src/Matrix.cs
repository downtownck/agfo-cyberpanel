// AGFO Remote istemcisi - Matrix (Continuwuity) mesajlasma
// Hub her bilgisayar icin hesap acar ve erisim anahtarini verir (t:"mx"). Mesajlar sunucuda saklanir;
// cevrimdisi bilgisayara giden mesaj acilinca ulasir. Iki bilgisayar arasinda tek ozel oda: #dm_<kimlikA>_<kimlikB>.
// Yalnizca .NET Framework 4 (HttpWebRequest + JavaScriptSerializer); ek kutuphane yok.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace AgfoRemote
{
    internal class MxMessage
    {
        public string Peer, EventId, TxnId, Body;
        public long Ts;
        public bool FromMe, Live;
    }

    internal class Matrix
    {
        const string Filter = "{\"room\":{\"timeline\":{\"limit\":30,\"types\":[\"m.room.message\",\"m.room.member\"]},\"state\":{\"types\":[\"m.room.member\"]},\"ephemeral\":{\"not_types\":[\"*\"]},\"account_data\":{\"not_types\":[\"*\"]}},\"presence\":{\"not_types\":[\"*\"]},\"account_data\":{\"not_types\":[\"*\"]}}";

        public readonly string Hs, User, Token, Server;
        readonly SynchronizationContext ui;
        readonly JavaScriptSerializer js = new JavaScriptSerializer();
        readonly object gate = new object();
        readonly Dictionary<string, string> rooms = new Dictionary<string, string>();    // karsi kimlik -> oda
        readonly Dictionary<string, string> roomPeer = new Dictionary<string, string>(); // oda -> karsi kimlik
        string since;
        volatile bool running;
        Thread worker;
        int txnSeq;

        public event Action<MxMessage> Message;
        public event Action<bool> Online;

        public Matrix(string hs, string user, string token, string server)
        {
            Hs = hs.TrimEnd('/'); User = user; Token = token; Server = server;
            ui = SynchronizationContext.Current;
            js.MaxJsonLength = 64 * 1024 * 1024;
            LoadState();
        }

        public static string UserOf(string cid, string server) { return "@m" + (cid ?? "").ToLowerInvariant() + ":" + server; }
        public static string CidOf(string userId)
        {
            if (string.IsNullOrEmpty(userId) || !userId.StartsWith("@m")) return null;
            int i = userId.IndexOf(':'); if (i < 3) return null;
            return userId.Substring(2, i - 2);
        }
        string Me { get { return CidOf(User); } }

        // ---------------- durum dosyasi ----------------
        static string StatePath { get { return Path.Combine(Config.Dir, "mx.json"); } }
        void LoadState()
        {
            try
            {
                if (!File.Exists(StatePath)) return;
                Dictionary<string, object> d = js.Deserialize<Dictionary<string, object>>(File.ReadAllText(StatePath, Encoding.UTF8));
                if (Json.Str(d, "user") != User) return;
                since = Json.Str(d, "since"); if (since.Length == 0) since = null;
                Dictionary<string, object> r = Json.Obj(d, "rooms");
                if (r != null) foreach (KeyValuePair<string, object> kv in r) { rooms[kv.Key] = Convert.ToString(kv.Value); roomPeer[Convert.ToString(kv.Value)] = kv.Key; }
            }
            catch { }
        }
        void SaveState()
        {
            try
            {
                Dictionary<string, object> r = new Dictionary<string, object>();
                lock (gate) foreach (KeyValuePair<string, string> kv in rooms) r[kv.Key] = kv.Value;
                File.WriteAllText(StatePath, js.Serialize(Json.Make("user", User, "since", since ?? "", "rooms", r)), Encoding.UTF8);
            }
            catch { }
        }

        // ---------------- HTTP ----------------
        Dictionary<string, object> Req(string method, string path, object body, int timeoutMs, out int status)
        {
            status = 0;
            HttpWebRequest r = (HttpWebRequest)WebRequest.Create(Hs + path);
            r.Method = method; r.Timeout = timeoutMs; r.ReadWriteTimeout = timeoutMs;
            r.Headers["Authorization"] = "Bearer " + Token;
            r.Accept = "application/json";
            if (body != null)
            {
                byte[] b = Encoding.UTF8.GetBytes(js.Serialize(body));
                r.ContentType = "application/json"; r.ContentLength = b.Length;
                using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
            }
            HttpWebResponse resp;
            try { resp = (HttpWebResponse)r.GetResponse(); }
            catch (WebException ex) { resp = ex.Response as HttpWebResponse; if (resp == null) throw; }
            using (resp)
            using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
            {
                status = (int)resp.StatusCode;
                string t = sr.ReadToEnd();
                try { return js.Deserialize<Dictionary<string, object>>(t) ?? new Dictionary<string, object>(); } catch { return new Dictionary<string, object>(); }
            }
        }
        Dictionary<string, object> Req(string method, string path, object body) { int st; return Req(method, path, body, 30000, out st); }

        static string E(string s) { return Uri.EscapeDataString(s); }

        static IEnumerable<Dictionary<string, object>> Events(Dictionary<string, object> parent, string key)
        {
            Dictionary<string, object> o = Json.Obj(parent, key);
            if (o == null) yield break;
            foreach (object x in Ui.Arr(o, "events")) { Dictionary<string, object> e = x as Dictionary<string, object>; if (e != null) yield return e; }
        }

        void Post(Action a) { if (ui != null) ui.Post(delegate { a(); }, null); else a(); }

        // ---------------- esitleme ----------------
        public void Start()
        {
            if (running) return;
            running = true;
            worker = new Thread(Loop); worker.IsBackground = true; worker.Start();
        }
        public void Stop() { running = false; }

        void Loop()
        {
            int delay = 2; bool up = false;
            while (running)
            {
                try
                {
                    int st;
                    bool live = since != null;
                    string q = "/_matrix/client/v3/sync?timeout=30000&filter=" + E(Filter) + (since != null ? "&since=" + E(since) : "");
                    Dictionary<string, object> d = Req("GET", q, null, 90000, out st);
                    if (st == 401) { Updater.Log("matrix: oturum gecersiz"); Post(delegate { if (Online != null) Online(false); }); running = false; break; }
                    if (st != 200) throw new Exception("sync " + st);
                    if (!up) { up = true; Post(delegate { if (Online != null) Online(true); }); }
                    Handle(d, live);
                    string nb = Json.Str(d, "next_batch");
                    if (nb.Length > 0) { since = nb; SaveState(); }
                    delay = 2;
                }
                catch (Exception ex)
                {
                    if (up) { up = false; Post(delegate { if (Online != null) Online(false); }); }
                    Updater.Log("matrix sync: " + ex.Message);
                    Thread.Sleep(delay * 1000); delay = Math.Min(delay * 2, 60);
                }
            }
        }

        void Handle(Dictionary<string, object> d, bool live)
        {
            Dictionary<string, object> rs = Json.Obj(d, "rooms");
            if (rs == null) return;
            // davetler: kabul et
            Dictionary<string, object> inv = Json.Obj(rs, "invite");
            if (inv != null)
            {
                foreach (KeyValuePair<string, object> kv in inv)
                {
                    string inviter = null;
                    foreach (Dictionary<string, object> e in Events(kv.Value as Dictionary<string, object>, "invite_state"))
                        if (Json.Str(e, "type") == "m.room.member" && Json.Str(e, "state_key") == User) inviter = Json.Str(e, "sender");
                    string peer = CidOf(inviter);
                    try { Req("POST", "/_matrix/client/v3/rooms/" + E(kv.Key) + "/join", new Dictionary<string, object>()); } catch { }
                    if (peer != null) lock (gate) { if (!rooms.ContainsKey(peer)) rooms[peer] = kv.Key; roomPeer[kv.Key] = peer; }
                }
            }
            Dictionary<string, object> join = Json.Obj(rs, "join");
            if (join == null) return;
            foreach (KeyValuePair<string, object> kv in join)
            {
                Dictionary<string, object> room = kv.Value as Dictionary<string, object>;
                string roomId = kv.Key, peer;
                lock (gate) roomPeer.TryGetValue(roomId, out peer);
                if (peer == null)
                {
                    foreach (string sec in new[] { "state", "timeline" })
                        foreach (Dictionary<string, object> e in Events(room, sec))
                            if (Json.Str(e, "type") == "m.room.member" && Json.Str(e, "state_key") != User && CidOf(Json.Str(e, "state_key")) != null) peer = CidOf(Json.Str(e, "state_key"));
                    if (peer != null) lock (gate) { roomPeer[roomId] = peer; if (!rooms.ContainsKey(peer)) rooms[peer] = roomId; }
                }
                foreach (Dictionary<string, object> e in Events(room, "timeline"))
                {
                    if (Json.Str(e, "type") != "m.room.message") continue;
                    Dictionary<string, object> c = Json.Obj(e, "content");
                    string mt = Json.Str(c, "msgtype");
                    if (mt != "m.text" && mt != "m.notice" && mt != "m.emote") continue;
                    string sender = Json.Str(e, "sender");
                    bool me = sender == User;
                    string p = me ? peer : CidOf(sender);
                    if (p == null) continue;
                    if (!me && peer == null) lock (gate) { roomPeer[roomId] = p; if (!rooms.ContainsKey(p)) rooms[p] = roomId; }
                    MxMessage msg = new MxMessage
                    {
                        Peer = p, EventId = Json.Str(e, "event_id"), Body = Json.Str(c, "body"), FromMe = me, Live = live,
                        TxnId = Json.Str(Json.Obj(e, "unsigned"), "transaction_id")
                    };
                    long.TryParse(Json.Str(e, "origin_server_ts"), out msg.Ts);
                    Post(delegate { if (Message != null) Message(msg); });
                }
            }
        }

        // ---------------- oda ----------------
        string AliasLocal(string peer)
        {
            string a = Me, b = (peer ?? "").ToLowerInvariant();
            return string.CompareOrdinal(a, b) < 0 ? "dm_" + a + "_" + b : "dm_" + b + "_" + a;
        }

        string FindRoom(string peer)
        {
            peer = (peer ?? "").ToLowerInvariant();
            lock (gate) { string r; if (rooms.TryGetValue(peer, out r)) return r; }
            int st;
            Dictionary<string, object> d = Req("GET", "/_matrix/client/v3/directory/room/" + E("#" + AliasLocal(peer) + ":" + Server), null, 30000, out st);
            if (st != 200) return null;
            string id = Json.Str(d, "room_id");
            Req("POST", "/_matrix/client/v3/join/" + E(id), new Dictionary<string, object>(), 30000, out st);
            if (st != 200) return null;
            lock (gate) { rooms[peer] = id; roomPeer[id] = peer; }
            SaveState();
            return id;
        }

        string EnsureRoom(string peer)
        {
            peer = (peer ?? "").ToLowerInvariant();
            string id = FindRoom(peer);
            if (id != null) return id;
            int st;
            Dictionary<string, object> body = Json.Make("preset", "trusted_private_chat", "is_direct", true, "visibility", "private",
                "room_alias_name", AliasLocal(peer), "invite", new[] { UserOf(peer, Server) });
            Dictionary<string, object> d = Req("POST", "/_matrix/client/v3/createRoom", body, 30000, out st);
            if (st == 200) id = Json.Str(d, "room_id");
            else if (Json.Str(d, "errcode") == "M_ROOM_IN_USE") id = FindRoom(peer);
            else throw new Exception(Json.Str(d, "error").Length > 0 ? Json.Str(d, "error") : "oda açılamadı (" + st + ")");
            if (id == null) throw new Exception("oda bulunamadı");
            lock (gate) { rooms[peer] = id; roomPeer[id] = peer; }
            SaveState();
            return id;
        }

        public string NewTxn() { return "agfo" + DateTime.UtcNow.Ticks + "_" + Interlocked.Increment(ref txnSeq); }

        public void Send(string peer, string text, string txn, Action<string> fail)
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                try
                {
                    string room = EnsureRoom(peer);
                    int st;
                    Dictionary<string, object> d = Req("PUT", "/_matrix/client/v3/rooms/" + E(room) + "/send/m.room.message/" + E(txn),
                        Json.Make("msgtype", "m.text", "body", text), 30000, out st);
                    if (st != 200) throw new Exception(Json.Str(d, "error").Length > 0 ? Json.Str(d, "error") : "gönderilemedi (" + st + ")");
                }
                catch (Exception ex) { Updater.Log("matrix gonderim: " + ex.Message); Post(delegate { if (fail != null) fail(ex.Message); }); }
            });
        }

        public void History(string peer, Action<List<MxMessage>> done)
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                List<MxMessage> list = new List<MxMessage>();
                try
                {
                    string room = FindRoom(peer);
                    if (room != null)
                    {
                        Dictionary<string, object> d = Req("GET", "/_matrix/client/v3/rooms/" + E(room) + "/messages?dir=b&limit=80&filter=" + E("{\"types\":[\"m.room.message\"]}"), null);
                        foreach (object x in Ui.Arr(d, "chunk"))
                        {
                            Dictionary<string, object> e = x as Dictionary<string, object>; if (e == null) continue;
                            Dictionary<string, object> c = Json.Obj(e, "content");
                            if (Json.Str(c, "body").Length == 0) continue;
                            MxMessage m = new MxMessage { Peer = peer, EventId = Json.Str(e, "event_id"), Body = Json.Str(c, "body"), FromMe = Json.Str(e, "sender") == User,
                                TxnId = Json.Str(Json.Obj(e, "unsigned"), "transaction_id") };
                            long.TryParse(Json.Str(e, "origin_server_ts"), out m.Ts);
                            list.Add(m);
                        }
                        list.Reverse();
                    }
                }
                catch (Exception ex) { Updater.Log("matrix gecmis: " + ex.Message); }
                Post(delegate { done(list); });
            });
        }

        public static string Time(long ts)
        {
            if (ts <= 0) return DateTime.Now.ToString("HH:mm");
            DateTime t = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc).AddMilliseconds(ts).ToLocalTime();
            return t.Date == DateTime.Today ? t.ToString("HH:mm") : t.ToString("dd.MM HH:mm");
        }
    }
}
