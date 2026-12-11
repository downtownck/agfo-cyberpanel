// AGFO Remote istemcisi - ekran oturumunda ortak pano: metin iki yonde anlik, dosyalar parti halinde aktarilir.
// Her iki tarafta da ayni sinif kullanilir. Kendi yaptigimiz pano degisikligi (sira numarasiyla) geri gonderilmez.
// Dosya partisi: once "clipbegin" (parti, adet, ust ogeler), sonra her dosya Transfers ile "clip"+"rel" alanlariyla gelir;
// hepsi gelince pano dosya listesi olarak doldurulur (istenirse karsida Ctrl+V basilir).
using System;
using System.Collections.Generic;
using System.Collections.Specialized;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class ClipSync : IDisposable
    {
        public const long MaxFiles = 200L * 1024 * 1024;   // pano ile en fazla 200 MB
        const int MaxText = 1024 * 1024;

        [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
        [DllImport("user32.dll", SetLastError = true)] static extern bool AddClipboardFormatListener(IntPtr h);
        [DllImport("user32.dll", SetLastError = true)] static extern bool RemoveClipboardFormatListener(IntPtr h);

        // Pano degisikligini dinleyen gorunmez pencere
        class Watch : NativeWindow
        {
            public event Action Changed;
            public Watch()
            {
                CreateParams cp = new CreateParams();
                cp.Parent = new IntPtr(-3); // HWND_MESSAGE
                CreateHandle(cp);
                AddClipboardFormatListener(Handle);
            }
            protected override void WndProc(ref Message m)
            {
                if (m.Msg == 0x031D && Changed != null) { try { Changed(); } catch { } }
                base.WndProc(ref m);
            }
            public void Close() { try { RemoveClipboardFormatListener(Handle); } catch { } try { DestroyHandle(); } catch { } }
        }

        class Batch { public int Count, Got, Failed; public string[] Names; public bool Paste; public string Dir; }

        public bool Enabled;
        readonly Watch watch;
        readonly Action<string> textCopied;
        readonly Action<string[]> filesCopied;
        readonly Dictionary<string, Batch> batches = new Dictionary<string, Batch>();
        readonly Dictionary<string, string> fidBatch = new Dictionary<string, string>();
        uint ownSeq;
        string lastText;

        public event Action PasteRequested;     // dosyalar geldi, Ctrl+V istenmisti
        public event Action<string> Note;        // durum cubugu icin kisa bilgi

        public static string Root { get { return Path.Combine(Path.GetTempPath(), "AGFO Remote Pano"); } }

        public ClipSync(Action<string> onText, Action<string[]> onFiles)
        {
            textCopied = onText; filesCopied = onFiles;
            try { watch = new Watch(); watch.Changed += OnChanged; } catch { }
        }

        public static uint Seq() { try { return GetClipboardSequenceNumber(); } catch { return 0; } }

        void OnChanged()
        {
            if (!Enabled) return;
            if (Seq() == ownSeq) return;
            try
            {
                if (Clipboard.ContainsText())
                {
                    string t = Clipboard.GetText();
                    if (t == null || t.Length == 0 || t.Length > MaxText || t == lastText) return;
                    lastText = t;
                    if (textCopied != null) textCopied(t);
                }
                else if (Clipboard.ContainsFileDropList() && filesCopied != null)
                {
                    StringCollection sc = Clipboard.GetFileDropList();
                    string[] a = new string[sc.Count]; sc.CopyTo(a, 0);
                    filesCopied(a);
                }
            }
            catch { }
        }

        static void Retry(Action a)
        {
            for (int i = 0; i < 6; i++)
            {
                try { a(); return; } catch { System.Threading.Thread.Sleep(40); }
            }
        }

        public void SetText(string t)
        {
            if (!Enabled || string.IsNullOrEmpty(t) || t.Length > MaxText) return;
            lastText = t;
            Retry(delegate { Clipboard.SetText(t); });
            ownSeq = Seq();
        }

        public void SetFiles(string[] paths)
        {
            StringCollection sc = new StringCollection();
            foreach (string p in paths) if (File.Exists(p) || Directory.Exists(p)) sc.Add(p);
            if (sc.Count == 0) return;
            Retry(delegate { Clipboard.SetFileDropList(sc); });
            ownSeq = Seq();
        }

        // Bu bilgisayarin panosundaki dosyalar (yoksa null)
        public static string[] LocalFiles()
        {
            try
            {
                if (!Clipboard.ContainsFileDropList()) return null;
                StringCollection sc = Clipboard.GetFileDropList();
                string[] a = new string[sc.Count]; sc.CopyTo(a, 0);
                return a.Length > 0 ? a : null;
            }
            catch { return null; }
        }

        // Pano ogelerini (dosya ve klasor) gonderilecek dosyalara acar: (tam yol, goreli klasor)
        public static List<KeyValuePair<string, string>> Expand(string[] items, out long total, out string[] tops)
        {
            List<KeyValuePair<string, string>> outp = new List<KeyValuePair<string, string>>();
            List<string> names = new List<string>();
            total = 0;
            foreach (string it in items)
            {
                if (File.Exists(it))
                {
                    outp.Add(new KeyValuePair<string, string>(it, ""));
                    names.Add(Path.GetFileName(it));
                    try { total += new FileInfo(it).Length; } catch { }
                }
                else if (Directory.Exists(it))
                {
                    string top = new DirectoryInfo(it).Name;
                    names.Add(top);
                    try
                    {
                        foreach (string f in Directory.GetFiles(it, "*", SearchOption.AllDirectories))
                        {
                            string rel = Path.GetDirectoryName(f).Substring(it.TrimEnd('\\').Length).TrimStart('\\');
                            outp.Add(new KeyValuePair<string, string>(f, rel.Length > 0 ? top + "\\" + rel : top));
                            try { total += new FileInfo(f).Length; } catch { }
                            if (total > MaxFiles) break;
                        }
                    }
                    catch { }
                }
                if (total > MaxFiles) break;
            }
            tops = names.ToArray();
            return outp;
        }

        static string SafeRel(string rel)
        {
            List<string> parts = new List<string>();
            foreach (string p in (rel ?? "").Split('\\', '/'))
            {
                string s = Transfers.SafeName(p);
                if (p.Trim().Length == 0 || p == "." || p == "..") continue;
                parts.Add(s);
            }
            return string.Join("\\", parts.ToArray());
        }

        static string SafeId(string id)
        {
            string s = "";
            foreach (char c in id ?? "") if (char.IsLetterOrDigit(c)) s += c;
            return s.Length == 0 ? "x" : (s.Length > 40 ? s.Substring(0, 40) : s);
        }

        public void Begin(string id, int count, string[] names, bool paste)
        {
            string dir = Path.Combine(Root, SafeId(id));
            try { Directory.CreateDirectory(dir); } catch { }
            batches[SafeId(id)] = new Batch { Count = count, Names = names, Paste = paste, Dir = dir };
            if (count == 0) Complete(SafeId(id));
            else if (Note != null) Note("Pano: " + count + " dosya alınıyor…");
        }

        // Transfers icin hedef yol (pano dosyasi degilse null)
        public string Target(Dictionary<string, object> m)
        {
            string b = SafeId(Json.Str(m, "clip"));
            Batch bt;
            if (Json.Str(m, "clip").Length == 0 || !batches.TryGetValue(b, out bt)) return null;
            fidBatch[Json.Str(m, "fid")] = b;
            string rel = SafeRel(Json.Str(m, "rel"));
            string dir = rel.Length > 0 ? Path.Combine(bt.Dir, rel) : bt.Dir;
            return Path.Combine(dir, Transfers.SafeName(Json.Str(m, "name")));
        }

        public bool Owns(string fid) { return fidBatch.ContainsKey(fid); }

        public void Arrived(string fid, string err)
        {
            string b;
            if (!fidBatch.TryGetValue(fid, out b)) return;
            fidBatch.Remove(fid);
            Batch bt;
            if (!batches.TryGetValue(b, out bt)) return;
            bt.Got++;
            if (err != null) bt.Failed++;
            if (bt.Got >= bt.Count) Complete(b);
        }

        void Complete(string b)
        {
            Batch bt = batches[b];
            batches.Remove(b);
            List<string> paths = new List<string>();
            foreach (string n in bt.Names ?? new string[0]) paths.Add(Path.Combine(bt.Dir, Transfers.SafeName(n)));
            SetFiles(paths.ToArray());
            if (Note != null) Note(bt.Failed > 0 ? "Pano: " + bt.Failed + " dosya alınamadı" : "Pano: dosyalar hazır, yapıştırabilirsiniz");
            if (bt.Paste && PasteRequested != null) PasteRequested();
        }

        public void Dispose()
        {
            Enabled = false;
            if (watch != null) watch.Close();
        }
    }
}
