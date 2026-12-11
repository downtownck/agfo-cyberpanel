// AGFO Remote istemcisi - ana pencere: kisi listesi, cevrimici durum, baglanti istekleri
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Media;
using System.Windows.Forms;
using Microsoft.Win32;

namespace AgfoRemote
{
    internal class MainForm : Form
    {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string RunName = "AGFORemote";

        readonly Config cfg;
        readonly Hub hub;
        readonly ListView list;
        readonly Label status;
        readonly Button connect;
        readonly CheckBox autostart;
        readonly NotifyIcon tray;
        readonly LinkLabel nameLink;
        readonly bool startHidden;
        bool exiting;
        string myId = "";
        string waitingSid;
        ViewerForm viewer;
        HostSession host;
        AcceptForm asking;

        static readonly Color Ink = Color.FromArgb(31, 37, 71);
        static readonly Color Violet = Color.FromArgb(90, 69, 240);
        static readonly Color Orange = Color.FromArgb(255, 95, 61);
        static readonly Color Ok = Color.FromArgb(15, 123, 92);
        static readonly Color Dim = Color.FromArgb(120, 126, 160);

        public MainForm(Config c, bool hidden)
        {
            cfg = c; startHidden = hidden;
            Text = "AGFO Remote";
            Size = new Size(460, 600);
            MinimumSize = new Size(380, 400);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;

            Panel head = new Panel();
            head.Dock = DockStyle.Top; head.Height = 56;
            head.BackColor = Color.FromArgb(43, 26, 107);
            Label title = new Label();
            title.Text = "AGFO Remote"; title.ForeColor = Color.White;
            title.Font = new Font("Segoe UI", 14f, FontStyle.Bold); title.AutoSize = true; title.Location = new Point(14, 13);
            head.Controls.Add(title);
            nameLink = new LinkLabel();
            nameLink.AutoSize = true; nameLink.LinkBehavior = LinkBehavior.NeverUnderline;
            nameLink.LinkColor = Color.FromArgb(201, 205, 242); nameLink.ActiveLinkColor = Color.White;
            nameLink.Font = new Font("Segoe UI", 9.5f); nameLink.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            nameLink.LinkClicked += delegate { Rename(); };
            head.Controls.Add(nameLink);
            head.Resize += delegate { nameLink.Location = new Point(head.Width - nameLink.Width - 14, 20); };

            list = new ListView();
            list.View = View.Details; list.FullRowSelect = true; list.MultiSelect = false; list.HideSelection = false;
            list.HeaderStyle = ColumnHeaderStyle.Nonclickable; list.BorderStyle = BorderStyle.None;
            list.Dock = DockStyle.Fill; list.Font = new Font("Segoe UI", 10.5f);
            list.Columns.Add("Ad", 170); list.Columns.Add("Durum", 100); list.Columns.Add("Bilgisayar", 150);
            list.DoubleClick += delegate { Connect(); };
            list.SelectedIndexChanged += delegate { UpdateButtons(); };

            Panel foot = new Panel();
            foot.Dock = DockStyle.Bottom; foot.Height = 92; foot.BackColor = Color.FromArgb(243, 244, 252);

            connect = new Button();
            connect.Text = "Bağlan"; connect.FlatStyle = FlatStyle.Flat; connect.FlatAppearance.BorderSize = 0;
            connect.BackColor = Orange; connect.ForeColor = Color.White; connect.Font = new Font("Segoe UI", 10.5f, FontStyle.Bold);
            connect.Anchor = AnchorStyles.Top | AnchorStyles.Right; connect.Size = new Size(120, 34);
            connect.Click += delegate { if (waitingSid != null) Cancel(); else Connect(); };
            foot.Controls.Add(connect);

            status = new Label();
            status.AutoSize = false; status.ForeColor = Dim; status.Location = new Point(12, 12); status.Size = new Size(280, 40);
            status.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            foot.Controls.Add(status);

            autostart = new CheckBox();
            autostart.Text = "Windows ile başlat"; autostart.AutoSize = true; autostart.Location = new Point(12, 58);
            autostart.ForeColor = Ink; autostart.Checked = IsAutostart();
            autostart.CheckedChanged += delegate { SetAutostart(autostart.Checked); };
            foot.Controls.Add(autostart);
            foot.Resize += delegate { connect.Location = new Point(foot.Width - connect.Width - 12, 12); status.Width = foot.Width - connect.Width - 36; };

            Controls.Add(list);
            Controls.Add(foot);
            Controls.Add(head);

            tray = new NotifyIcon();
            tray.Icon = SystemIcons.Application; tray.Text = "AGFO Remote"; tray.Visible = true;
            ContextMenu menu = new ContextMenu();
            menu.MenuItems.Add("Aç", delegate { ShowMain(); });
            menu.MenuItems.Add("Adı değiştir", delegate { ShowMain(); Rename(); });
            menu.MenuItems.Add("Çıkış", delegate { exiting = true; Close(); });
            tray.ContextMenu = menu;
            tray.DoubleClick += delegate { ShowMain(); };

            hub = new Hub(cfg);
            hub.State += OnState;
            hub.Message += OnMessage;
            hub.Binary += OnBinary;
            SetStatus("Bağlanıyor…", Dim);
            UpdateButtons();
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            if (string.IsNullOrEmpty(cfg.DeviceName))
            {
                cfg.DeviceName = Config.DefaultName();
                if (!startHidden)
                    using (NameForm nf = new NameForm(cfg.DeviceName))
                        if (nf.ShowDialog(this) == DialogResult.OK) cfg.DeviceName = nf.Value;
                cfg.SaveDevice();
            }
            ShowName();
            hub.Start();
            if (startHidden) BeginInvoke((MethodInvoker)delegate { Hide(); });
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!exiting && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true; Hide();
                tray.ShowBalloonTip(3000, "AGFO Remote", "Arka planda çalışmaya devam ediyor.", ToolTipIcon.Info);
                return;
            }
            if (host != null) host.Stop();
            hub.Stop();
            tray.Visible = false;
            base.OnFormClosing(e);
        }

        void ShowMain() { Show(); WindowState = FormWindowState.Normal; Activate(); }

        void ShowName()
        {
            nameLink.Text = cfg.DeviceName + " · Değiştir";
            nameLink.Location = new Point(nameLink.Parent.Width - nameLink.PreferredWidth - 14, 20);
        }

        void Rename()
        {
            using (NameForm nf = new NameForm(cfg.DeviceName))
            {
                if (nf.ShowDialog(this) != DialogResult.OK || nf.Value == cfg.DeviceName) return;
                cfg.DeviceName = nf.Value; cfg.SaveDevice(); ShowName();
                hub.SendJson(Json.Make("t", "rename", "name", cfg.DeviceName));
            }
        }

        void SetStatus(string s, Color c) { status.Text = s; status.ForeColor = c; }

        void OnState(bool up, string msg)
        {
            if (up) SetStatus("Bağlı", Ok);
            else SetStatus("Sunucuya bağlanılamıyor · yeniden deneniyor", Orange);
            tray.Text = up ? "AGFO Remote · bağlı" : "AGFO Remote · bağlantı yok";
            if (!up) { EndViewer("bağlantı koptu"); EndHost(); }
        }

        void OnMessage(Dictionary<string, object> m)
        {
            string t = Json.Str(m, "t");
            switch (t)
            {
                case "welcome":
                    Dictionary<string, object> me = Json.Obj(m, "me");
                    myId = Json.Str(me, "id");
                    Text = "AGFO Remote — " + Json.Str(me, "name");
                    latest = Json.Str(m, "cv");
                    TryUpdate();
                    break;
                case "peers": FillList(m); break;
                case "error": SetStatus(Json.Str(m, "msg"), Orange); break;
                case "waiting":
                    waitingSid = Json.Str(m, "sid");
                    SetStatus(Json.Str(Json.Obj(m, "to"), "name") + " izin veriyor mu? Bekleniyor…", Violet);
                    UpdateButtons();
                    break;
                case "answer":
                    waitingSid = null; UpdateButtons();
                    if (!Json.Bool(m, "ok")) { SetStatus(Json.Str(m, "msg"), Orange); break; }
                    SetStatus("Bağlı", Ok);
                    viewer = new ViewerForm(hub, Json.Str(m, "sid"), Json.Str(Json.Obj(m, "peer"), "name"));
                    viewer.FormClosed += delegate { viewer = null; };
                    viewer.Show(); viewer.Activate();
                    break;
                case "incoming": Incoming(Json.Str(m, "sid"), Json.Str(Json.Obj(m, "from"), "name")); break;
                case "start":
                    EndHost();
                    host = new HostSession(hub, Json.Str(m, "sid"), Json.Str(Json.Obj(m, "peer"), "name"));
                    host.Start();
                    break;
                case "in": case "ack": if (host != null) host.OnMessage(m); break;
                case "info": break;
                case "end":
                    string reason = Json.Str(m, "reason");
                    if (asking != null) { asking.Close(); asking = null; }
                    if (waitingSid != null) { waitingSid = null; UpdateButtons(); SetStatus(reason, Orange); }
                    EndViewer(reason);
                    if (host != null) { EndHost(); tray.ShowBalloonTip(3000, "AGFO Remote", "Ekran paylaşımı bitti.", ToolTipIcon.Info); }
                    break;
            }
        }

        void OnBinary(byte[] data) { if (viewer != null) viewer.OnFrame(data); }

        void EndViewer(string reason)
        {
            if (viewer != null) { ViewerForm v = viewer; viewer = null; v.CloseByServer(reason); SetStatus(reason, Dim); }
        }
        void EndHost() { if (host != null) { host.Stop(); host = null; } }

        // Sunucuda yeni istemci surumu varsa ve oturum yoksa guncelle; oturum varsa sonra tekrar dene
        string latest = "";
        System.Windows.Forms.Timer updTimer;
        void TryUpdate()
        {
            if (!Updater.ShouldRun(latest)) return;
            if (host != null || viewer != null || waitingSid != null || asking != null)
            {
                if (updTimer == null)
                {
                    updTimer = new System.Windows.Forms.Timer();
                    updTimer.Interval = 60000;
                    updTimer.Tick += delegate { TryUpdate(); };
                    updTimer.Start();
                }
                return;
            }
            if (updTimer != null) { updTimer.Stop(); updTimer.Dispose(); updTimer = null; }
            bool hidden = !Visible;
            Updater.Start(cfg, latest, hidden,
                delegate (string msg) { BeginInvoke((MethodInvoker)delegate { SetStatus(msg, Violet); }); },
                delegate () { BeginInvoke((MethodInvoker)delegate { exiting = true; Close(); }); },
                delegate (string err) { BeginInvoke((MethodInvoker)delegate { SetStatus(err, Orange); }); });
        }

        void FillList(Dictionary<string, object> m)
        {
            string sel = list.SelectedItems.Count > 0 ? (string)list.SelectedItems[0].Tag : null;
            object arr; m.TryGetValue("peers", out arr);
            object[] peers = arr as object[];
            if (peers == null && arr is System.Collections.ArrayList) peers = ((System.Collections.ArrayList)arr).ToArray();
            list.BeginUpdate();
            list.Items.Clear();
            if (peers != null)
            {
                foreach (object o in peers)
                {
                    Dictionary<string, object> p = o as Dictionary<string, object>;
                    if (p == null) continue;
                    string id = Json.Str(p, "id");
                    bool me = id == myId, on = Json.Bool(p, "online"), busy = Json.Bool(p, "busy");
                    ListViewItem it = new ListViewItem(Json.Str(p, "name") + (me ? " (siz)" : ""));
                    it.SubItems.Add(me ? "Siz" : (!on ? "Çevrimdışı" : (busy ? "Oturumda" : "Çevrimiçi")));
                    it.SubItems.Add(Json.Str(p, "host"));
                    it.Tag = id;
                    it.UseItemStyleForSubItems = true;
                    it.ForeColor = me ? Dim : (on ? (busy ? Violet : Ok) : Dim);
                    if (on && !me) it.Font = new Font(list.Font, FontStyle.Bold);
                    list.Items.Add(it);
                    if (id == sel) it.Selected = true;
                }
            }
            list.EndUpdate();
            UpdateButtons();
        }

        void UpdateButtons()
        {
            if (waitingSid != null) { connect.Text = "Vazgeç"; connect.Enabled = true; connect.BackColor = Violet; return; }
            connect.Text = "Bağlan"; connect.BackColor = Orange;
            bool ok = false;
            if (list.SelectedItems.Count > 0)
            {
                ListViewItem it = list.SelectedItems[0];
                ok = (string)it.Tag != myId && it.SubItems[1].Text == "Çevrimiçi";
            }
            connect.Enabled = ok && viewer == null && host == null;
            connect.BackColor = connect.Enabled ? Orange : Color.FromArgb(200, 203, 220);
        }

        void Connect()
        {
            if (list.SelectedItems.Count == 0 || waitingSid != null || viewer != null || host != null) return;
            ListViewItem it = list.SelectedItems[0];
            if ((string)it.Tag == myId || it.SubItems[1].Text != "Çevrimiçi") return;
            hub.SendJson(Json.Make("t", "request", "to", (string)it.Tag));
        }

        void Cancel() { hub.SendJson(Json.Make("t", "end")); }

        void Incoming(string sid, string from)
        {
            if (asking != null) { asking.Close(); asking = null; }
            SystemSounds.Asterisk.Play();
            asking = new AcceptForm(from);
            asking.Answered += delegate (bool accept)
            {
                hub.SendJson(Json.Make("t", "answer", "sid", sid, "accept", accept));
                asking = null;
            };
            asking.Show();
            asking.Activate();
            try { Native.SetForegroundWindow(asking.Handle); } catch { }
        }

        static bool IsAutostart()
        {
            try { using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey)) return k != null && k.GetValue(RunName) != null; } catch { return false; }
        }
        static void SetAutostart(bool on)
        {
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey, true))
                {
                    if (k == null) return;
                    if (on) k.SetValue(RunName, "\"" + Application.ExecutablePath + "\" /gizli");
                    else k.DeleteValue(RunName, false);
                }
            }
            catch { }
        }
    }

    // Gelen baglanti istegi: "X ekraniniza baglanmak istiyor"  [Izin ver] [Reddet]
    internal class AcceptForm : Form
    {
        public event Action<bool> Answered;
        readonly Timer timer;
        int left = 40;
        bool done;
        readonly Button reject;

        public AcceptForm(string from)
        {
            Text = "AGFO Remote";
            FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
            TopMost = true; StartPosition = FormStartPosition.CenterScreen; ShowInTaskbar = true;
            Size = new Size(440, 210); BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;

            Label l = new Label();
            l.Text = from + " ekranınıza bağlanmak istiyor.";
            l.Font = new Font("Segoe UI", 11.5f, FontStyle.Bold); l.ForeColor = Color.FromArgb(31, 37, 71);
            l.SetBounds(20, 22, 390, 54);
            Controls.Add(l);

            Label l2 = new Label();
            l2.Text = "İzin verirseniz ekranınızı görebilir ve fare/klavyeyi kullanabilir.";
            l2.ForeColor = Color.FromArgb(91, 98, 133); l2.SetBounds(20, 76, 390, 40);
            Controls.Add(l2);

            Button allow = new Button();
            allow.Text = "İzin ver"; allow.FlatStyle = FlatStyle.Flat; allow.FlatAppearance.BorderSize = 0;
            allow.BackColor = Color.FromArgb(255, 95, 61); allow.ForeColor = Color.White; allow.Font = new Font("Segoe UI", 10f, FontStyle.Bold);
            allow.SetBounds(196, 122, 104, 34);
            allow.Click += delegate { Finish(true); };
            Controls.Add(allow);

            reject = new Button();
            reject.Text = "Reddet (40)"; reject.FlatStyle = FlatStyle.Flat;
            reject.SetBounds(308, 122, 104, 34);
            reject.Click += delegate { Finish(false); };
            Controls.Add(reject);
            CancelButton = reject;

            timer = new Timer(); timer.Interval = 1000;
            timer.Tick += delegate { left--; reject.Text = "Reddet (" + left + ")"; if (left <= 0) Finish(false); };
            timer.Start();
        }

        void Finish(bool accept)
        {
            if (done) return; done = true;
            timer.Stop();
            if (Answered != null) Answered(accept);
            Close();
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            timer.Stop();
            if (!done) { done = true; if (Answered != null) Answered(false); }
            base.OnFormClosed(e);
        }
    }
}
