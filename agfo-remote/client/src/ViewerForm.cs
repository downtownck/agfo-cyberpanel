// AGFO Remote istemcisi - izleyen taraf: karsi ekrani gosterir, fare/klavyeyi gonderir
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class ViewerForm : Form, ISessionView
    {
        readonly Hub hub;
        readonly string sid;
        readonly ScreenBox box;
        readonly CheckBox control;
        readonly Label stats;
        bool closedByServer;
        Bitmap back;
        int statFrames; long statBytes; DateTime statT0 = DateTime.UtcNow;

        public ViewerForm(Hub h, string sessionId, string peer)
        {
            hub = h; sid = sessionId;
            Text = "AGFO Remote — " + peer;
            Size = new Size(1280, 800);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(23, 32, 92);
            KeyPreview = false;

            Panel bar = new Panel();
            bar.Dock = DockStyle.Top; bar.Height = 38;
            bar.BackColor = Color.FromArgb(43, 26, 107);

            Label l = new Label();
            l.Text = peer; l.ForeColor = Color.White; l.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            l.AutoSize = true; l.Location = new Point(12, 10);
            bar.Controls.Add(l);

            stats = new Label();
            stats.ForeColor = Color.FromArgb(201, 205, 242); stats.Font = new Font("Segoe UI", 9f);
            stats.AutoSize = true; stats.Location = new Point(200, 12);
            bar.Controls.Add(stats);

            control = new CheckBox();
            control.Text = "Kontrol"; control.Checked = true; control.ForeColor = Color.White;
            control.Font = new Font("Segoe UI", 9.5f); control.AutoSize = true;
            control.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            control.Location = new Point(bar.Width - 200, 10);
            control.TabStop = false;
            bar.Controls.Add(control);

            Button end = new Button();
            end.Text = "Bitir"; end.FlatStyle = FlatStyle.Flat; end.FlatAppearance.BorderSize = 0;
            end.BackColor = Color.FromArgb(255, 95, 61); end.ForeColor = Color.White;
            end.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            end.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            end.SetBounds(bar.Width - 100, 5, 88, 28);
            end.TabStop = false;
            end.Click += delegate { Close(); };
            bar.Controls.Add(end);

            box = new ScreenBox(this);
            box.Dock = DockStyle.Fill;
            Controls.Add(box);
            Controls.Add(bar);
            bar.Resize += delegate { control.Left = bar.Width - 200; end.Left = bar.Width - 100; };
            Shown += delegate { box.Focus(); };
            Deactivate += delegate { ReleaseModifiers(); };
        }

        public string Sid { get { return sid; } }
        public bool ControlOn { get { return control.Checked; } }

        // Ileti: [tur=2][u16 W][u16 H][u16 adet] + adet x ([u16 x][u16 y][u16 w][u16 h][u32 boy][JPEG])
        public void OnReply(Dictionary<string, object> m) { }

        public void OnFrame(byte[] data)
        {
            try
            {
                using (MemoryStream ms = new MemoryStream(data))
                using (BinaryReader br = new BinaryReader(ms))
                {
                    if (br.ReadByte() == 2)
                    {
                        int w = br.ReadUInt16(), h = br.ReadUInt16(), n = br.ReadUInt16();
                        if (back == null || back.Width != w || back.Height != h)
                        {
                            Bitmap nb = new Bitmap(w, h, System.Drawing.Imaging.PixelFormat.Format24bppRgb);
                            using (Graphics g0 = Graphics.FromImage(nb)) g0.Clear(Color.Black);
                            back = nb; box.SetImage(nb);
                        }
                        using (Graphics g = Graphics.FromImage(back))
                        {
                            for (int i = 0; i < n; i++)
                            {
                                int x = br.ReadUInt16(), y = br.ReadUInt16(), rw = br.ReadUInt16(), rh = br.ReadUInt16();
                                int len = (int)br.ReadUInt32();
                                byte[] j = br.ReadBytes(len);
                                using (MemoryStream js = new MemoryStream(j))
                                using (Image img = Image.FromStream(js))
                                    g.DrawImage(img, new Rectangle(x, y, rw, rh));
                            }
                        }
                        box.Invalidate();
                    }
                }
            }
            catch { }
            hub.SendJson(Json.Make("t", "ack"));
            statFrames++; statBytes += data.Length;
            double sec = (DateTime.UtcNow - statT0).TotalSeconds;
            if (sec >= 1)
            {
                stats.Text = string.Format("{0:0} kare/sn · {1:0} KB/sn", statFrames / sec, statBytes / 1024.0 / sec);
                statFrames = 0; statBytes = 0; statT0 = DateTime.UtcNow;
            }
        }

        public void SendInput(string e, int x, int y, int b, int d, int vk)
        {
            if (!control.Checked) return;
            hub.SendJson(Json.Make("t", "in", "e", e, "x", x, "y", y, "b", b, "d", d, "vk", vk));
        }

        // pencere odagi kaybedince karsida basili kalmis tus birakmamak icin
        void ReleaseModifiers()
        {
            int[] vks = { 0x10, 0x11, 0x12, 0x5B, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5 };
            foreach (int vk in vks) hub.SendJson(Json.Make("t", "in", "e", "ku", "x", 0, "y", 0, "b", 0, "d", 0, "vk", vk));
        }

        public void CloseByServer(string reason) { closedByServer = true; Close(); }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            ReleaseModifiers();
            if (!closedByServer) hub.SendJson(Json.Make("t", "end"));
            box.SetImage(null); back = null;
            base.OnFormClosed(e);
        }
    }

    // Karsi ekrani cizen, fare ve klavyeyi yakalayan alan
    internal class ScreenBox : Control
    {
        readonly ViewerForm owner;
        Bitmap image;
        Rectangle drawn;
        DateTime lastMove = DateTime.MinValue;

        public ScreenBox(ViewerForm o)
        {
            owner = o;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint |
                     ControlStyles.Selectable | ControlStyles.ResizeRedraw, true);
            BackColor = Color.FromArgb(15, 21, 54);
            TabStop = true;
        }

        public void SetImage(Bitmap b)
        {
            Bitmap old = image; image = b;
            if (old != null) old.Dispose();
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(BackColor);
            if (image == null)
            {
                TextRenderer.DrawText(e.Graphics, "Ekran bekleniyor…", new Font("Segoe UI", 12f), ClientRectangle, Color.FromArgb(201, 205, 242),
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                return;
            }
            float s = Math.Min((float)Width / image.Width, (float)Height / image.Height);
            int w = (int)(image.Width * s), h = (int)(image.Height * s);
            drawn = new Rectangle((Width - w) / 2, (Height - h) / 2, w, h);
            e.Graphics.InterpolationMode = InterpolationMode.HighQualityBilinear;
            e.Graphics.DrawImage(image, drawn);
        }

        bool Map(Point p, out int x, out int y)
        {
            x = y = 0;
            if (image == null || drawn.Width <= 0 || drawn.Height <= 0) return false;
            int px = Math.Max(0, Math.Min(drawn.Width - 1, p.X - drawn.Left));
            int py = Math.Max(0, Math.Min(drawn.Height - 1, p.Y - drawn.Top));
            x = (int)((long)px * 65535 / Math.Max(1, drawn.Width - 1));
            y = (int)((long)py * 65535 / Math.Max(1, drawn.Height - 1));
            return true;
        }

        static int Btn(MouseButtons b) { return b == MouseButtons.Right ? 1 : (b == MouseButtons.Middle ? 2 : 0); }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if ((DateTime.UtcNow - lastMove).TotalMilliseconds < 30) return;
            lastMove = DateTime.UtcNow;
            int x, y; if (Map(e.Location, out x, out y)) owner.SendInput("mm", x, y, 0, 0, 0);
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e); Focus();
            int x, y; if (Map(e.Location, out x, out y)) owner.SendInput("md", x, y, Btn(e.Button), 0, 0);
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            int x, y; if (Map(e.Location, out x, out y)) owner.SendInput("mu", x, y, Btn(e.Button), 0, 0);
        }
        protected override void OnMouseWheel(MouseEventArgs e)
        {
            base.OnMouseWheel(e);
            owner.SendInput("wh", 0, 0, 0, e.Delta, 0);
        }

        protected override bool IsInputKey(Keys keyData) { return true; }
        protected override bool ProcessDialogKey(Keys keyData) { return false; }
        protected override void OnKeyDown(KeyEventArgs e)
        {
            e.Handled = true; e.SuppressKeyPress = true;
            owner.SendInput("kd", 0, 0, 0, 0, (int)e.KeyCode);
        }
        protected override void OnKeyUp(KeyEventArgs e)
        {
            e.Handled = true;
            owner.SendInput("ku", 0, 0, 0, 0, (int)e.KeyCode);
        }
        protected override void OnPreviewKeyDown(PreviewKeyDownEventArgs e) { e.IsInputKey = true; base.OnPreviewKeyDown(e); }
    }
}
