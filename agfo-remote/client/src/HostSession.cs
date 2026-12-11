// AGFO Remote istemcisi - ekran paylasan taraf: ekran karesi gonderme, girdi uygulama, bilgi cubugu
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class HostSession
    {
        const int MaxWidth = 1600;
        const long Quality = 60L;

        readonly Hub hub;
        readonly string sid;
        readonly string peer;
        BannerForm banner;
        Thread worker;
        volatile bool running;
        int credit = 1;              // izleyici onayi gelmeden en fazla 1 kare
        readonly object gate = new object();
        byte[] lastHash;
        int lastW, lastH;

        public HostSession(Hub h, string sessionId, string peerName) { hub = h; sid = sessionId; peer = peerName; }
        public string Sid { get { return sid; } }

        public void Start()
        {
            running = true;
            banner = new BannerForm(peer);
            banner.EndClicked += delegate { hub.SendJson(Json.Make("t", "end")); };
            banner.Show();
            worker = new Thread(Loop);
            worker.IsBackground = true;
            worker.Start();
        }

        public void Stop()
        {
            running = false;
            lock (gate) Monitor.PulseAll(gate);
            if (banner != null) { try { banner.Close(); } catch { } banner = null; }
        }

        public void OnMessage(Dictionary<string, object> m)
        {
            string t = Json.Str(m, "t");
            if (t == "ack") { lock (gate) { credit = 1; Monitor.PulseAll(gate); } return; }
            if (t != "in" || !running) return;
            string e = Json.Str(m, "e");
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

        void Loop()
        {
            ImageCodecInfo jpeg = ImageCodecInfo.GetImageEncoders().First(c => c.MimeType == "image/jpeg");
            EncoderParameters ep = new EncoderParameters(1);
            ep.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, Quality);
            MD5 md5 = MD5.Create();
            while (running)
            {
                lock (gate)
                {
                    while (running && credit <= 0) Monitor.Wait(gate, 5000);
                    if (!running) break;
                }
                DateTime t0 = DateTime.UtcNow;
                byte[] frame = null;
                try { frame = Capture(jpeg, ep); } catch { }
                if (frame != null)
                {
                    byte[] h = md5.ComputeHash(frame);
                    if (lastHash == null || !h.SequenceEqual(lastHash))
                    {
                        lastHash = h;
                        lock (gate) credit = 0;
                        hub.SendBinary(frame);
                    }
                }
                int spent = (int)(DateTime.UtcNow - t0).TotalMilliseconds;
                Thread.Sleep(Math.Max(40, 120 - spent));   // en fazla ~8-10 kare/sn
            }
        }

        byte[] Capture(ImageCodecInfo jpeg, EncoderParameters ep)
        {
            Rectangle b = Screen.PrimaryScreen.Bounds;
            using (Bitmap full = new Bitmap(b.Width, b.Height, PixelFormat.Format24bppRgb))
            {
                using (Graphics g = Graphics.FromImage(full))
                {
                    g.CopyFromScreen(b.Left, b.Top, 0, 0, b.Size, CopyPixelOperation.SourceCopy);
                    DrawCursor(g, b);
                }
                int w = b.Width, h = b.Height;
                if (w > MaxWidth) { h = (int)((long)h * MaxWidth / w); w = MaxWidth; }
                if (w != lastW || h != lastH)
                {
                    lastW = w; lastH = h;
                    hub.SendJson(Json.Make("t", "info", "w", w, "h", h, "sw", b.Width, "sh", b.Height));
                }
                using (MemoryStream ms = new MemoryStream())
                {
                    if (w == b.Width) full.Save(ms, jpeg, ep);
                    else
                    {
                        using (Bitmap small = new Bitmap(w, h, PixelFormat.Format24bppRgb))
                        {
                            using (Graphics g2 = Graphics.FromImage(small))
                            {
                                g2.InterpolationMode = InterpolationMode.HighQualityBilinear;
                                g2.DrawImage(full, 0, 0, w, h);
                            }
                            small.Save(ms, jpeg, ep);
                        }
                    }
                    return ms.ToArray();
                }
            }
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

        public BannerForm(string peer)
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
            BackColor = Color.FromArgb(43, 26, 107);
            Size = new Size(460, 40);
            Rectangle wa = Screen.PrimaryScreen.WorkingArea;
            Location = new Point(wa.Left + (wa.Width - Width) / 2, wa.Top);

            Label l = new Label();
            l.Text = peer + " ekranınızı görüyor";
            l.ForeColor = Color.White;
            l.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            l.AutoSize = false;
            l.TextAlign = ContentAlignment.MiddleLeft;
            l.SetBounds(14, 0, 330, 40);
            Controls.Add(l);

            Button btn = new Button();
            btn.Text = "Bitir";
            btn.FlatStyle = FlatStyle.Flat;
            btn.FlatAppearance.BorderSize = 0;
            btn.BackColor = Color.FromArgb(255, 95, 61);
            btn.ForeColor = Color.White;
            btn.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            btn.SetBounds(360, 6, 88, 28);
            btn.Click += delegate { if (EndClicked != null) EndClicked(this, EventArgs.Empty); };
            Controls.Add(btn);
        }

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
