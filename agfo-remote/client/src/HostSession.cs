// AGFO Remote istemcisi - ekran paylasan taraf: ekran karesi gonderme, girdi uygulama, bilgi cubugu
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class HostSession : IHostSession
    {
        // Goruntu ayari (izleyici secer): 0 Hiz, 1 Dengeli, 2 Kalite
        static readonly int[] ModeWidth = { 1280, 1600, 2560 };
        static readonly long[] ModeQuality = { 40L, 60L, 82L };
        static readonly int[] ModeInterval = { 25, 40, 60 };
        static readonly int[] ModeCredit = { 4, 3, 3 };
        volatile int mode = 1;
        int MaxWidth { get { return ModeWidth[mode]; } }
        int MaxCredit { get { return ModeCredit[mode]; } }

        readonly Hub hub;
        readonly string sid;
        readonly string peer;
        BannerForm banner;
        Thread worker;
        volatile bool running;
        int credit = 3;
        DateTime lastStall = DateTime.MinValue;              // izleyici onayi gelmeden en fazla 3 ileti yolda
        readonly object gate = new object();
        int lastW, lastH;

        FileHost files;
        ShellHost shell;
        ClipSync clip;
        bool usedFiles, usedShell;
        System.Net.Sockets.TcpListener lanListener;
        volatile LanLink lan;

        readonly bool trusted;   // istek yapan guvenilir bilgisayar (yonetici islemleri yalniz ona)
        public HostSession(Hub h, string sessionId, string peerName, bool peerTrusted) { hub = h; sid = sessionId; peer = peerName; trusted = peerTrusted; }
        public string Sid { get { return sid; } }

        public void Start()
        {
            running = true;
            banner = new BannerForm(peer + " ekranınızı görüyor");
            banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
            banner.Show();
            // ortak pano: izleyici "clipmode" ile acar
            clip = new ClipSync(delegate (string t) { hub.SendJson(Json.Make("t", "info", "e", "clip", "s", t)); }, SendClipFiles);
            clip.PasteRequested += delegate
            {
                Native.Key(0x11, true); Native.Key(0x56, true); Native.Key(0x56, false); Native.Key(0x11, false);
            };
            StartLan();
            worker = new Thread(Loop);
            worker.IsBackground = true;
            worker.Start();
        }

        public void Stop()
        {
            running = false;
            lock (gate) Monitor.PulseAll(gate);
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
            if (files != null) { try { files.Stop(); } catch { } files = null; }
            if (shell != null) { try { shell.Stop(); } catch { } shell = null; }
            if (clip != null) { clip.Dispose(); clip = null; }
            try { if (lanListener != null) lanListener.Stop(); } catch { }
            lanListener = null;
            LanLink l = lan; lan = null;
            if (l != null) l.Close();
        }

        // Ayni agdaki izleyiciye dogrudan yol teklif et (izleyici baglanamazsa sunucu yolu surer)
        void StartLan()
        {
            try
            {
                List<object> ips = LanLink.LocalIPs();
                if (ips.Count == 0) return;
                int port;
                byte[] key = LanLink.NewKey();
                lanListener = LanLink.Listen(out port);
                LanLink.AcceptLoop(lanListener, key, OnLan);
                hub.SendJson(Json.Make("t", "info", "e", "lan", "ips", ips, "port", port, "key", Convert.ToBase64String(key)));
            }
            catch (Exception ex) { Updater.Log("yerel ag dinlenemedi: " + ex.Message); }
        }

        void OnLan(LanLink l)
        {
            if (!running || lan != null) { l.Close(); return; }
            l.Received += delegate (byte type, byte[] data)
            {
                if (type != LanLink.TJson) return;
                Dictionary<string, object> m = Json.Parse(Encoding.UTF8.GetString(data));
                if (m == null) return;
                string t = Json.Str(m, "t");
                if (t == "ack") { lock (gate) { credit = Math.Min(MaxCredit, credit + 1); Monitor.PulseAll(gate); } }
                else if (t == "in") ApplyInput(m);
            };
            l.Closed += delegate
            {
                if (lan != l) return;
                lan = null;
                Updater.Log("yerel ag baglantisi kapandi, sunucu yoluna donuldu");
                lock (gate) { credit = MaxCredit; Monitor.PulseAll(gate); }
                ForceFull();
            };
            lan = l;
            lock (gate) { credit = MaxCredit; Monitor.PulseAll(gate); }
            ForceFull();
            Updater.Log("yerel ag baglantisi: " + l.Remote);
        }

        FileHost Files()
        {
            if (files == null) { files = new FileHost(hub, peer, false, clip); files.Start(); }
            return files;
        }

        void Banner()
        {
            if (banner == null) return;
            string t = peer + " ekranınızı görüyor";
            if (usedFiles) t += " · dosyalar";
            if (usedShell) t += " · komut satırı";
            banner.SetText(t);
        }

        // Ekran sahibinin panosundaki dosyalari izleyiciye gonder (200 MB'a kadar)
        void SendClipFiles(string[] items)
        {
            long total; string[] tops;
            List<KeyValuePair<string, string>> list = ClipSync.Expand(items, out total, out tops);
            if (total > ClipSync.MaxFiles) { hub.SendJson(Json.Make("t", "info", "e", "clipnote", "s", "Panodaki dosyalar 200 MB'tan büyük; Dosyalar panelini kullanın")); return; }
            if (list.Count == 0) return;
            string batch = Guid.NewGuid().ToString("N");
            hub.SendJson(Json.Make("t", "info", "e", "clipbegin", "batch", batch, "count", list.Count, "names", new List<object>(tops)));
            FileHost f = Files();
            foreach (KeyValuePair<string, string> it in list)
            {
                try { f.Tx.SendFile(it.Key, null, Json.Make("clip", batch, "rel", it.Value)); } catch { }
            }
        }

        public void OnMessage(Dictionary<string, object> m)
        {
            string t = Json.Str(m, "t");
            if (t == "ack") { lock (gate) { credit = Math.Min(MaxCredit, credit + 1); Monitor.PulseAll(gate); } return; }
            if (t == "in" && Json.Str(m, "e") == "full") { ForceFull(); return; }
            if (t == "in" && Json.Str(m, "e") == "cad")
            {
                string note;
                if (!trusted) note = "Ctrl+Alt+Del yalnızca güvenilir bilgisayardan gönderilebilir";
                else
                {
                    bool? r = SecureDesktop.Sas();
                    note = r == null ? "Kilit ekranı desteği bu bilgisayarda kurulu değil (yönetici modu gerekiyor)"
                        : r == true ? "Ctrl+Alt+Del gönderildi" : "Ctrl+Alt+Del gönderilemedi";
                }
                hub.SendJson(Json.Make("t", "info", "e", "clipnote", "s", note));
                return;
            }
            if (t == "in" && Json.Str(m, "e") == "adminps")
            {
                string note;
                if (!trusted) note = "Yönetici PowerShell yalnızca güvenilir bilgisayardan açılabilir";
                else if (!Elevation.IsAdmin) note = "Bu bilgisayarda yönetici modu açık değil (karşıda bir kez Windows onayı gerekiyor)";
                else note = Elevation.OpenAdminPowerShell() ? "Yönetici PowerShell açıldı" : "Yönetici PowerShell açılamadı";
                hub.SendJson(Json.Make("t", "info", "e", "clipnote", "s", note));
                return;
            }
            if (t == "op")
            {
                string o = Json.Str(m, "o");
                if (o == "in" || o == "kill")
                {
                    if (shell == null) { shell = new ShellHost(hub, peer, false); shell.Start(); }
                    if (!usedShell) { usedShell = true; Banner(); }
                    shell.OnMessage(m);
                }
                else
                {
                    if ((o == "ls" || o == "get" || o == "mkdir") && !usedFiles) { usedFiles = true; Banner(); }
                    Files().OnMessage(m);
                }
                return;
            }
            if (t == "in" && clip != null)
            {
                string ce = Json.Str(m, "e");
                if (ce == "clipmode") { clip.Enabled = Json.Int(m, "d") == 1; return; }
                if (ce == "clip") { clip.SetText(Json.Str(m, "s")); return; }
                if (ce == "clipbegin")
                {
                    List<string> nm = new List<string>();
                    foreach (object o in Ui.Arr(m, "names")) nm.Add(Convert.ToString(o));
                    Files();
                    clip.Begin(Json.Str(m, "batch"), Json.Int(m, "count"), nm.ToArray(), Json.Bool(m, "paste"));
                    return;
                }
            }
            if (t == "in" && Json.Str(m, "e") == "q") { int q = Json.Int(m, "d"); if (q >= 0 && q <= 2 && q != mode) { mode = q; ForceFull(); lock (gate) Monitor.PulseAll(gate); } return; }
            if (t != "in" || !running) return;
            ApplyInput(m);
        }

        void ApplyInput(Dictionary<string, object> m)
        {
            if (!running) return;
            string e = Json.Str(m, "e");
            // kilit ekrani / yonetici onayi acikken klavye-fare sistem yardimcisi uzerinden (guvenilir bilgisayar)
            if (trusted && SecureDesktop.Foreign &&
                SecureDesktop.Input(e, Json.Int(m, "x"), Json.Int(m, "y"), Json.Int(m, "b"), Json.Int(m, "d"), Json.Int(m, "vk"))) return;
            switch (e)
            {
                case "mm": Native.MouseMove(Json.Int(m, "x"), Json.Int(m, "y")); break;
                case "md": Native.MouseMove(Json.Int(m, "x"), Json.Int(m, "y")); Native.MouseButton(Json.Int(m, "b"), true); break;
                case "mu": Native.MouseMove(Json.Int(m, "x"), Json.Int(m, "y")); Native.MouseButton(Json.Int(m, "b"), false); break;
                case "wh": Native.Wheel(Json.Int(m, "d")); break;
                case "kd": Native.Key(Json.Int(m, "vk"), true); break;
                case "ku": Native.Key(Json.Int(m, "vk"), false); break;
            }
        }

        // Ekran parcalara (Tile x Tile) bolunur; yalnizca degisen parcalar, satir satir birlesik
        // dikdortgenler halinde JPEG olarak gonderilir. Ileti bicimi (ikili):
        //   [1 bayt tur=2][u16 W][u16 H][u16 adet] + adet x ([u16 x][u16 y][u16 w][u16 h][u32 boy][JPEG])
        const int Tile = 64;
        byte[] prev;

        void Loop()
        {
            ImageCodecInfo jpeg = ImageCodecInfo.GetImageEncoders().First(c => c.MimeType == "image/jpeg");
            EncoderParameters ep = new EncoderParameters(1);
            int epMode = -1;
            lock (gate) credit = MaxCredit;
            while (running)
            {
                int md = mode;
                if (md != epMode) { ep.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, ModeQuality[md]); epMode = md; }
                bool stalled = false;
                lock (gate)
                {
                    // onay 3 sn gelmezse kare/onay yolda kaybolmus demektir: beklemeyi birak (donma olmasin)
                    DateTime w0 = DateTime.UtcNow;
                    while (running && credit <= 0)
                    {
                        Monitor.Wait(gate, 500);
                        if (credit <= 0 && (DateTime.UtcNow - w0).TotalMilliseconds > 3000) { credit = MaxCredit; stalled = true; break; }
                    }
                    if (!running) break;
                }
                if (stalled)
                {
                    LanLink sl = lan;
                    DateTime now = DateTime.UtcNow;
                    if (sl != null && (now - lastStall).TotalSeconds < 20)
                    {
                        // yerel ag baglantisi takildi: kapat, sunucu yoluna gec
                        Updater.Log("yerel ag baglantisi takildi, sunucu yoluna geciliyor");
                        lan = null;
                        try { sl.Close(); } catch { }
                    }
                    else Updater.Log("goruntu onayi gelmedi (" + (sl != null ? "yerel ag" : "sunucu") + "), yeniden gonderiliyor");
                    lastStall = now;
                    ForceFull();
                }
                DateTime t0 = DateTime.UtcNow;
                byte[] msg = null;
                try { msg = CaptureDiff(jpeg, ep); } catch { }
                if (msg != null)
                {
                    lock (gate) credit--;
                    LanLink l = lan;
                    if (l == null || !l.Send(LanLink.TFrame, msg)) hub.SendBinary(msg);
                }
                int spent = (int)(DateTime.UtcNow - t0).TotalMilliseconds;
                Thread.Sleep(Math.Max(5, ModeInterval[md] - spent));
            }
        }

        public void ForceFull() { prev = null; }

        byte[] CaptureDiff(ImageCodecInfo jpeg, EncoderParameters ep)
        {
            Rectangle b = Screen.PrimaryScreen.Bounds;
            int w = b.Width, h = b.Height;
            if (w > MaxWidth) { h = (int)((long)h * MaxWidth / w); w = MaxWidth; }
            using (Bitmap frame = Grab(b, w, h))
            {
                if (w != lastW || h != lastH)
                {
                    lastW = w; lastH = h; prev = null;
                    hub.SendJson(Json.Make("t", "info", "w", w, "h", h, "sw", b.Width, "sh", b.Height));
                }
                Rectangle all = new Rectangle(0, 0, w, h);
                BitmapData bd = frame.LockBits(all, ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                int stride = bd.Stride;
                byte[] cur = new byte[stride * h];
                Marshal.Copy(bd.Scan0, cur, 0, cur.Length);
                frame.UnlockBits(bd);

                int cols = (w + Tile - 1) / Tile, rows = (h + Tile - 1) / Tile;
                List<Rectangle> rects = new List<Rectangle>();
                if (prev == null || prev.Length != cur.Length)
                {
                    rects.Add(all);
                }
                else
                {
                    bool[] ch = new bool[cols];
                    int changed = 0;
                    for (int ty = 0; ty < rows; ty++)
                    {
                        int y0 = ty * Tile, y1 = Math.Min(h, y0 + Tile);
                        for (int tx = 0; tx < cols; tx++)
                        {
                            int x0 = tx * Tile, bw = (Math.Min(w, x0 + Tile) - x0) * 3;
                            bool diff = false;
                            for (int y = y0; y < y1 && !diff; y++)
                            {
                                int o = y * stride + x0 * 3;
                                for (int i = 0; i < bw; i++) { if (cur[o + i] != prev[o + i]) { diff = true; break; } }
                            }
                            ch[tx] = diff;
                            if (diff) changed++;
                        }
                        for (int tx = 0; tx < cols; )
                        {
                            if (!ch[tx]) { tx++; continue; }
                            int s0 = tx; while (tx < cols && ch[tx]) tx++;
                            int x0 = s0 * Tile, x1 = Math.Min(w, tx * Tile);
                            rects.Add(new Rectangle(x0, y0, x1 - x0, y1 - y0));
                        }
                    }
                    if (changed == 0) return null;
                    if (changed * 10 > cols * rows * 6) { rects.Clear(); rects.Add(all); }
                    else rects = MergeVertical(rects);
                }
                prev = cur;

                using (MemoryStream ms = new MemoryStream())
                using (BinaryWriter bw = new BinaryWriter(ms))
                {
                    bw.Write((byte)2); bw.Write((ushort)w); bw.Write((ushort)h); bw.Write((ushort)rects.Count);
                    foreach (Rectangle r in rects)
                    {
                        byte[] j;
                        using (Bitmap part = frame.Clone(r, PixelFormat.Format24bppRgb))
                        using (MemoryStream js = new MemoryStream()) { part.Save(js, jpeg, ep); j = js.ToArray(); }
                        bw.Write((ushort)r.X); bw.Write((ushort)r.Y); bw.Write((ushort)r.Width); bw.Write((ushort)r.Height);
                        bw.Write((uint)j.Length); bw.Write(j);
                    }
                    bw.Flush();
                    return ms.ToArray();
                }
            }
        }

        // Ayni x ve genislikteki ust uste dikdortgenleri birlestir (daha az JPEG basligi)
        static List<Rectangle> MergeVertical(List<Rectangle> rs)
        {
            List<Rectangle> outp = new List<Rectangle>();
            foreach (Rectangle r in rs)
            {
                int k = outp.FindIndex(o => o.X == r.X && o.Width == r.Width && o.Bottom == r.Y);
                if (k >= 0) { Rectangle o = outp[k]; outp[k] = new Rectangle(o.X, o.Y, o.Width, o.Height + r.Height); }
                else outp.Add(r);
            }
            return outp;
        }

        Bitmap Grab(Rectangle b, int w, int h)
        {
            if (trusted && SecureDesktop.Foreign)
            {
                int sw, sh;
                Bitmap sb = SecureDesktop.Grab(w, h, out sw, out sh);
                if (sb != null && sb.Width == w && sb.Height == h) return sb;
                if (sb != null) sb.Dispose();
            }
            Bitmap full = new Bitmap(b.Width, b.Height, PixelFormat.Format24bppRgb);
            using (Graphics g = Graphics.FromImage(full))
            {
                g.CopyFromScreen(b.Left, b.Top, 0, 0, b.Size, CopyPixelOperation.SourceCopy);
                DrawCursor(g, b);
            }
            if (w == b.Width) return full;
            Bitmap small = new Bitmap(w, h, PixelFormat.Format24bppRgb);
            using (Graphics g2 = Graphics.FromImage(small))
            {
                g2.InterpolationMode = InterpolationMode.Bilinear;
                g2.DrawImage(full, 0, 0, w, h);
            }
            full.Dispose();
            return small;
        }

        static void DrawCursor(Graphics g, Rectangle b)
        {
            try
            {
                Point p = Cursor.Position;
                Rectangle r = new Rectangle(p.X - b.Left, p.Y - b.Top, 32, 32);
                Cursors.Default.Draw(g, r);
            }
            catch { }
        }
    }

    // Ekran sahibinde ustte duran bilgi cubugu: "X ekraninizi goruyor  [Bitir]"
    internal class BannerForm : Form
    {
        public event EventHandler EndClicked;
        Label label;
        public void SetText(string t) { if (label != null) label.Text = t; }

        public BannerForm(string text)
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
            BackColor = Color.FromArgb(43, 26, 107);
            Size = new Size(560, 40);
            Rectangle wa = Screen.PrimaryScreen.WorkingArea;
            Location = new Point(wa.Left + (wa.Width - Width) / 2, wa.Top);

            Label l = new Label();
            label = l;
            l.Text = text;
            l.ForeColor = Color.White;
            l.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            l.AutoSize = false;
            l.TextAlign = ContentAlignment.MiddleLeft;
            l.SetBounds(14, 0, 430, 40);
            Controls.Add(l);

            Button btn = new Button();
            btn.Text = "Bitir";
            btn.FlatStyle = FlatStyle.Flat;
            btn.FlatAppearance.BorderSize = 0;
            btn.BackColor = Color.FromArgb(255, 95, 61);
            btn.ForeColor = Color.White;
            btn.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            btn.SetBounds(460, 6, 88, 28);
            btn.TabStop = false;
            btn.Click += delegate { if (EndClicked != null) EndClicked(this, EventArgs.Empty); };
            Controls.Add(btn);
        }

        // Cubuk klavye odagini almaz: izin veren kisi o an Enter'a basarsa oturum kapanmasin
        protected override bool ShowWithoutActivation { get { return true; } }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try { Native.SetWindowDisplayAffinity(Handle, Native.WDA_EXCLUDEFROMCAPTURE); } catch { }
        }

        protected override CreateParams CreateParams
        {
            get { CreateParams cp = base.CreateParams; cp.ExStyle |= 0x08000000 | 0x00000080; return cp; } // NOACTIVATE | TOOLWINDOW
        }
    }
}
