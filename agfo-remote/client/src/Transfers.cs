// AGFO Remote istemcisi - parcali dosya aktarimi
// Ayni kod hem izinsiz dosya gondermede (hub "fx") hem dosya oturumunda indirme/yuklemede ("op"/"opr") kullanilir.
// Akis: start -> (alan) ready -> data(seq, base64) ... -> done(n) ; alan her parca icin ack, sonunda ok verir.
// Parcalar dosyadaki yerlerine yazildigi icin sira karisa bile dosya dogru olusur.
using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;

namespace AgfoRemote
{
    internal class Transfers
    {
        public const int Chunk = 48 * 1024;
        const int Window = 8;

        // Giden iletiyi yonlendirme alanlariyla (t, to) gonderir
        readonly Func<Dictionary<string, object>, Task> send;
        // Gelen "start" icin yazilacak yerel yol; null donerse reddedilir
        readonly Func<Dictionary<string, object>, string> target;

        readonly Dictionary<string, Outgoing> outs = new Dictionary<string, Outgoing>();
        readonly Dictionary<string, Incoming> ins = new Dictionary<string, Incoming>();

        // fid, dosya adi, gelen mi, yerel yol, hata (null = tamam)
        public event Action<string, string, bool, string, string> Finished;
        // fid, dosya adi, gelen mi, aktarilan, toplam
        public event Action<string, string, bool, long, long> Progress;

        public Transfers(Func<Dictionary<string, object>, Task> send, Func<Dictionary<string, object>, string> target)
        {
            this.send = send; this.target = target;
        }

        class Outgoing { public string Fid, Name, Path; public FileStream Fs; public long Size, Sent; public int Seq, Acked; public bool Ready, Eof; }
        class Incoming { public string Fid, Name, Path; public FileStream Fs; public long Size, Got; public int Count, Total = -1; public HashSet<int> Seen = new HashSet<int>(); }

        DateTime lastActivity = DateTime.UtcNow;
        // 2 dakikadir hareketsiz kalan aktarim "suruyor" sayilmaz (takili kalan aktarim guncellemeyi engellemesin)
        public bool Busy { get { return (outs.Count > 0 || ins.Count > 0) && (DateTime.UtcNow - lastActivity).TotalMinutes < 2; } }

        public string SendFile(string path, string fid, Dictionary<string, object> extra)
        {
            if (fid == null) fid = Guid.NewGuid().ToString("N");
            FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            Outgoing o = new Outgoing { Fid = fid, Name = System.IO.Path.GetFileName(path), Path = path, Fs = fs, Size = fs.Length };
            outs[fid] = o;
            Dictionary<string, object> m = Json.Make("o", "start", "fid", fid, "name", o.Name, "size", o.Size);
            if (extra != null) foreach (KeyValuePair<string, object> kv in extra) m[kv.Key] = kv.Value;
            send(m);
            return fid;
        }

        public void Cancel(string fid)
        {
            send(Json.Make("o", "cancel", "fid", fid));
            Fail(fid, "iptal edildi");
        }

        public void CancelAll()
        {
            foreach (string f in new List<string>(outs.Keys)) Cancel(f);
            foreach (string f in new List<string>(ins.Keys)) Cancel(f);
        }

        // Aktarim iletisi ise isler ve true doner
        public bool Handle(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o"), fid = Json.Str(m, "fid");
            if (fid.Length == 0) return false;
            lastActivity = DateTime.UtcNow;
            Outgoing og; Incoming ic;
            switch (o)
            {
                case "start":
                    {
                        string name = SafeName(Json.Str(m, "name"));
                        long size = 0; long.TryParse(Json.Str(m, "size"), out size);
                        string path = null;
                        try { path = target(m); } catch { }
                        if (path == null) { send(Json.Make("o", "cancel", "fid", fid)); return true; }
                        try
                        {
                            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(path));
                            path = Unique(path);
                            FileStream fs = new FileStream(path, FileMode.CreateNew, FileAccess.Write);
                            ins[fid] = new Incoming { Fid = fid, Name = name, Path = path, Fs = fs, Size = size };
                            send(Json.Make("o", "ready", "fid", fid));
                            if (Progress != null) Progress(fid, name, true, 0, size);
                        }
                        catch (Exception ex) { send(Json.Make("o", "cancel", "fid", fid)); Raise(fid, name, true, path, "yazılamadı: " + ex.Message); }
                        return true;
                    }
                case "ready":
                    if (outs.TryGetValue(fid, out og)) { og.Ready = true; Pump(og); }
                    return true;
                case "ack":
                    if (outs.TryGetValue(fid, out og)) { og.Acked++; Pump(og); }
                    return true;
                case "ok":
                    if (outs.TryGetValue(fid, out og)) { outs.Remove(fid); try { og.Fs.Dispose(); } catch { } Raise(fid, og.Name, false, og.Path, null); }
                    return true;
                case "data":
                    if (ins.TryGetValue(fid, out ic))
                    {
                        int seq = Json.Int(m, "seq");
                        if (!ic.Seen.Add(seq)) return true;
                        try
                        {
                            byte[] b = Convert.FromBase64String(Json.Str(m, "d"));
                            ic.Fs.Seek((long)seq * Chunk, SeekOrigin.Begin);
                            ic.Fs.Write(b, 0, b.Length);
                            ic.Got += b.Length; ic.Count++;
                        }
                        catch (Exception ex) { send(Json.Make("o", "cancel", "fid", fid)); Fail(fid, "yazılamadı: " + ex.Message); return true; }
                        send(Json.Make("o", "ack", "fid", fid, "seq", seq));
                        if (Progress != null) Progress(fid, ic.Name, true, ic.Got, ic.Size);
                        CheckDone(ic);
                    }
                    return true;
                case "done":
                    if (ins.TryGetValue(fid, out ic)) { ic.Total = Json.Int(m, "n"); CheckDone(ic); }
                    return true;
                case "cancel":
                    Fail(fid, "karşı taraf iptal etti");
                    return true;
            }
            return false;
        }

        void Pump(Outgoing o)
        {
            if (!o.Ready) return;
            try
            {
                while (!o.Eof && o.Seq - o.Acked < Window)
                {
                    byte[] b = new byte[Chunk];
                    int n = 0, r;
                    while (n < Chunk && (r = o.Fs.Read(b, n, Chunk - n)) > 0) n += r;
                    if (n == 0) { o.Eof = true; send(Json.Make("o", "done", "fid", o.Fid, "n", o.Seq)); break; }
                    send(Json.Make("o", "data", "fid", o.Fid, "seq", o.Seq, "d", Convert.ToBase64String(b, 0, n)));
                    o.Seq++; o.Sent += n;
                    if (Progress != null) Progress(o.Fid, o.Name, false, o.Sent, o.Size);
                    if (n < Chunk) { o.Eof = true; send(Json.Make("o", "done", "fid", o.Fid, "n", o.Seq)); }
                }
            }
            catch (Exception ex) { send(Json.Make("o", "cancel", "fid", o.Fid)); Fail(o.Fid, "okunamadı: " + ex.Message); }
        }

        void CheckDone(Incoming ic)
        {
            if (ic.Total < 0 || ic.Count < ic.Total) return;
            ins.Remove(ic.Fid);
            try { ic.Fs.SetLength(ic.Got); ic.Fs.Dispose(); } catch { }
            send(Json.Make("o", "ok", "fid", ic.Fid));
            Raise(ic.Fid, ic.Name, true, ic.Path, null);
        }

        void Fail(string fid, string why)
        {
            Outgoing og; Incoming ic;
            if (outs.TryGetValue(fid, out og)) { outs.Remove(fid); try { og.Fs.Dispose(); } catch { } Raise(fid, og.Name, false, og.Path, why); }
            if (ins.TryGetValue(fid, out ic))
            {
                ins.Remove(fid);
                try { ic.Fs.Dispose(); File.Delete(ic.Path); } catch { }
                Raise(fid, ic.Name, true, ic.Path, why);
            }
        }

        void Raise(string fid, string name, bool incoming, string path, string err)
        {
            if (Finished != null) Finished(fid, name, incoming, path, err);
        }

        public static string SafeName(string n)
        {
            n = System.IO.Path.GetFileName(n ?? "");
            foreach (char c in System.IO.Path.GetInvalidFileNameChars()) n = n.Replace(c, '_');
            n = n.Trim().TrimEnd('.');
            return n.Length == 0 ? "dosya" : n;
        }

        public static string Unique(string path)
        {
            if (!File.Exists(path)) return path;
            string dir = System.IO.Path.GetDirectoryName(path), stem = System.IO.Path.GetFileNameWithoutExtension(path), ext = System.IO.Path.GetExtension(path);
            for (int i = 2; ; i++)
            {
                string p = System.IO.Path.Combine(dir, stem + " (" + i + ")" + ext);
                if (!File.Exists(p)) return p;
            }
        }

        public static string DownloadDir()
        {
            string d = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            return System.IO.Path.Combine(System.IO.Path.Combine(d, "Downloads"), "AGFO Remote");
        }

        public static string Size(long b)
        {
            if (b < 1024) return b + " B";
            if (b < 1024 * 1024) return (b / 1024.0).ToString("0") + " KB";
            if (b < 1024L * 1024 * 1024) return (b / 1048576.0).ToString("0.0") + " MB";
            return (b / 1073741824.0).ToString("0.00") + " GB";
        }
    }
}
