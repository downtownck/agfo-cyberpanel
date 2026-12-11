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
        ISessionView viewer;
        IHostSession host;
        AcceptForm asking;
        readonly ContextMenuStrip actions;
        readonly Dictionary<string, ChatForm> chats = new Dictionary<string, ChatForm>();
        readonly Dictionary<string, Transfers> pushes = new Dictionary<string, Transfers>();
        readonly Dictionary<string, string> names = new Dictionary<string, string>();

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
            list.DoubleClick += delegate { Request("screen"); };
            actions = new ContextMenuStrip();
            actions.Font = new Font("Segoe UI", 10f);
            actions.Items.Add("Ekranı gör", null, delegate { Request("screen"); });
            actions.Items.Add("Mesaj", null, delegate { OpenChat(Selected(), true); });
            actions.Items.Add("Dosya gönder", null, delegate { PickAndSend(Selected()); });
            actions.Items.Add("Dosyalara eriş", null, delegate { Request("files"); });
            actions.Items.Add("Komut satırı", null, delegate { Request("shell"); });
            actions.Opening += delegate (object s, System.ComponentModel.CancelEventArgs e)
            {
                string id = Selected();
                if (id == null) { e.Cancel = true; return; }
                bool free = waitingSid == null && viewer == null && host == null;
                actions.Items[0].Enabled = free; actions.Items[3].Enabled = free; actions.Items[4].Enabled = free;
            };
            list.MouseUp += delegate (object s, MouseEventArgs e)
            {
                if (e.Button != MouseButtons.Right) return;
                ListViewItem it = list.GetItemAt(e.X, e.Y);
                if (it == null) return;
                it.Selected = true;
                if (Selected() != null) actions.Show(list, e.Location);
            };
            list.SelectedIndexChanged += delegate { UpdateButtons(); };

            Panel foot = new Panel();
            foot.Dock = DockStyle.Bottom; foot.Height = 92; foot.BackColor = Color.FromArgb(243, 244, 252);

            connect = new Button();
            connect.Text = "Bağlan"; connect.FlatStyle = FlatStyle.Flat; connect.FlatAppearance.BorderSize = 0;
            connect.BackColor = Orange; connect.ForeColor = Color.White; connect.Font = new Font("Segoe UI", 10.5f, FontStyle.Bold);
            connect.Anchor = AnchorStyles.Top | AnchorStyles.Right; connect.Size = new Size(120, 34);
            connect.Click += delegate { if (waitingSid != null) Cancel(); else if (Selected() != null) actions.Show(connect, new Point(0, connect.Height)); };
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
                    {
                        waitingSid = null; UpdateButtons();
                        if (!Json.Bool(m, "ok")) { SetStatus(Json.Str(m, "msg"), Orange); break; }
                        SetStatus("Bağlı", Ok);
                        string pn = Json.Str(Json.Obj(m, "peer"), "name"), kind = Json.Str(m, "kind");
                        Form f;
                        if (kind == "files") f = new FilesForm(hub, pn);
                        else if (kind == "shell") f = new ShellForm(hub, pn);
                        else f = new ViewerForm(hub, Json.Str(m, "sid"), pn);
                        viewer = (ISessionView)f;
                        f.FormClosed += delegate { if (viewer == f) viewer = null; UpdateButtons(); };
                        f.Show(); f.Activate();
                        UpdateButtons();
                        break;
                    }
                case "incoming": Incoming(Json.Str(m, "sid"), Json.Str(Json.Obj(m, "from"), "name"), Json.Str(m, "kind")); break;
                case "start":
                    {
                        EndHost();
                        string pn = Json.Str(Json.Obj(m, "peer"), "name"), kind = Json.Str(m, "kind");
                        if (kind == "files") host = new FileHost(hub, pn);
                        else if (kind == "shell") host = new ShellHost(hub, pn);
                        else host = new HostSession(hub, Json.Str(m, "sid"), pn);
                        host.Start();
                        UpdateButtons();
                        break;
                    }
                case "in": case "ack": case "op": if (host != null) host.OnMessage(m); break;
                case "opr": if (viewer != null) viewer.OnReply(m); break;
                case "msg":
                    {
                        Dictionary<string, object> from = Json.Obj(m, "from");
                        ChatForm c = OpenChat(Json.Str(from, "id"), false, Json.Str(from, "name"));
                        if (c == null) break;
                        c.Incoming(Json.Str(m, "text"));
                        SystemSounds.Asterisk.Play();
                        if (!c.ContainsFocus) { try { Native.FlashWindow(c.Handle, true); } catch { } }
                        break;
                    }
                case "fx":
                    {
                        Dictionary<string, object> from = Json.Obj(m, "from");
                        string fidName = Json.Str(from, "name");
                        names[Json.Str(from, "id")] = fidName;
                        PushTx(Json.Str(from, "id")).Handle(m);
                        break;
                    }
                case "info": break;
                case "end":
                    string reason = Json.Str(m, "reason");
                    if (asking != null) { asking.Close(); asking = null; }
                    if (waitingSid != null) { waitingSid = null; UpdateButtons(); SetStatus(reason, Orange); }
                    EndViewer(reason);
                    if (host != null) { EndHost(); tray.ShowBalloonTip(3000, "AGFO Remote", "Oturum bitti.", ToolTipIcon.Info); }
                    UpdateButtons();
                    break;
            }
        }

        void OnBinary(byte[] data) { if (viewer != null) viewer.OnFrame(data); }

        void EndViewer(string reason)
        {
            if (viewer != null) { ISessionView v = viewer; viewer = null; v.CloseByServer(reason); SetStatus(reason, Dim); }
        }

        string Selected()
        {
            if (list.SelectedItems.Count == 0) return null;
            ListViewItem it = list.SelectedItems[0];
            if ((string)it.Tag == myId || it.SubItems[1].Text == "Çevrimdışı") return null;
            return (string)it.Tag;
        }

        string NameOf(string id) { string n; return names.TryGetValue(id ?? "", out n) ? n : "Bilgisayar"; }

        ChatForm OpenChat(string id, bool focus, string name = null)
        {
            if (string.IsNullOrEmpty(id)) return null;
            if (name != null) names[id] = name;
            ChatForm c;
            if (!chats.TryGetValue(id, out c) || c.IsDisposed)
            {
                c = new ChatForm(hub, id, NameOf(id));
                c.SendFileRequested += PickAndSend;
                c.FormClosed += delegate { chats.Remove(id); };
                chats[id] = c;
            }
            if (!c.Visible) c.Show();
            if (focus) { c.WindowState = FormWindowState.Normal; c.Activate(); }
            return c;
        }

        // izinsiz dosya gonderme: karsi bilgisayarda Indirilenler\AGFO Remote klasorune iner
        Transfers PushTx(string id)
        {
            Transfers t;
            if (pushes.TryGetValue(id, out t)) return t;
            t = new Transfers(delegate (Dictionary<string, object> m) { m["t"] = "fx"; m["to"] = id; return hub.SendJson(m); },
                delegate (Dictionary<string, object> m) { return System.IO.Path.Combine(Transfers.DownloadDir(), Transfers.SafeName(Json.Str(m, "name"))); });
            DateTime last = DateTime.MinValue;
            t.Progress += delegate (string fid, string name, bool inc, long done, long total)
            {
                if ((DateTime.Now - last).TotalMilliseconds < 400 && done < total) return;
                last = DateTime.Now;
                SetStatus((inc ? NameOf(id) + " dosya gönderiyor: " : "Gönderiliyor: ") + name + "  " + Transfers.Size(done) + " / " + Transfers.Size(total), Violet);
            };
            t.Finished += delegate (string fid, string name, bool inc, string path, string err)
            {
                string who = NameOf(id);
                string line = err != null ? name + ": " + err : (inc ? who + " dosya gönderdi: " + path : "Gönderildi: " + name);
                SetStatus(line, err != null ? Orange : Ok);
                ChatForm c;
                if (inc && err == null) OpenChat(id, false).Note(line);
                else if (chats.TryGetValue(id, out c) && !c.IsDisposed) c.Note(line);
            };
            pushes[id] = t;
            return t;
        }

        void PickAndSend(string id)
        {
            if (id == null) return;
            using (OpenFileDialog d = new OpenFileDialog())
            {
                d.Multiselect = true; d.Title = NameOf(id) + " · dosya gönder";
                if (d.ShowDialog(this) != DialogResult.OK) return;
                Transfers t = PushTx(id);
                foreach (string f in d.FileNames)
                {
                    try { t.SendFile(f, null, null); }
                    catch (Exception ex) { SetStatus(System.IO.Path.GetFileName(f) + ": " + ex.Message, Orange); }
                }
            }
        }
        void EndHost() { if (host != null) { host.Stop(); host = null; } }

        // Sunucuda yeni istemci surumu varsa ve oturum yoksa guncelle; oturum varsa sonra tekrar dene
        string latest = "";
        System.Windows.Forms.Timer updTimer;
        void TryUpdate()
        {
            if (!Updater.ShouldRun(latest)) return;
            bool moving = false;
            foreach (Transfers t in pushes.Values) if (t.Busy) moving = true;
            if (host != null || viewer != null || waitingSid != null || asking != null || moving)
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
                    names[id] = Json.Str(p, "name");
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
            connect.Enabled = ok;
            connect.BackColor = connect.Enabled ? Orange : Color.FromArgb(200, 203, 220);
        }

        void Request(string kind)
        {
            string id = Selected();
            if (id == null || waitingSid != null || viewer != null || host != null) return;
            hub.SendJson(Json.Make("t", "request", "to", id, "kind", kind));
        }

        void Cancel() { hub.SendJson(Json.Make("t", "end")); }

        void Incoming(string sid, string from, string kind)
        {
            if (asking != null) { asking.Close(); asking = null; }
            SystemSounds.Asterisk.Play();
            asking = new AcceptForm(from, kind);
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

        public AcceptForm(string from, string kind)
        {
            Text = "AGFO Remote";
            FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
            TopMost = true; StartPosition = FormStartPosition.CenterScreen; ShowInTaskbar = true;
            Size = new Size(440, 210); BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;

            Label l = new Label();
            l.Text = kind == "files" ? from + " dosyalarınıza erişmek istiyor." : kind == "shell" ? from + " komut satırınızı kullanmak istiyor." : from + " ekranınıza bağlanmak istiyor.";
            l.Font = new Font("Segoe UI", 11.5f, FontStyle.Bold); l.ForeColor = Color.FromArgb(31, 37, 71);
            l.SetBounds(20, 22, 390, 54);
            Controls.Add(l);

            Label l2 = new Label();
            l2.Text = kind == "files" ? "İzin verirseniz klasörlerinizi görebilir, dosya indirip yükleyebilir." : kind == "shell" ? "İzin verirseniz bu bilgisayarda sizin yetkinizle komut çalıştırabilir." : "İzin verirseniz ekranınızı görebilir ve fare/klavyeyi kullanabilir.";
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
