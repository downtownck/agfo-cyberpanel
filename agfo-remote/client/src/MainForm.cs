// AGFO Remote istemcisi - tek pencere: ust cubuk, sol menu (Uzaktan Baglanti, Bilgisayarlar, Mesajlar, Oturum),
// icerik alani, izin istegi seridi, durum cubugu. Mesaj, dosya, komut satiri ve uzak ekran ayni pencerede acilir.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Media;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

namespace AgfoRemote
{
    internal class MainForm : Form
    {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string RunName = "AGFORemote";

        class Peer { public string Id, Name, Host; public bool Online, Busy, Me; }

        readonly Config cfg;
        readonly Hub hub;
        readonly NotifyIcon tray;
        readonly bool startHidden;
        bool exiting, connected;
        string myId = "";
        string waitingSid;

        // yerlesim
        readonly Panel header, side, content, statusBar, acceptBar;
        readonly Label statusText, versionText, acceptText;
        readonly Panel statusDot;
        readonly Button acceptYes, acceptNo;
        readonly List<Button> navButtons = new List<Button>();
        Button navHome, navComputers, navMessages, navSession, navMachine;
        Control pageHome, pageComputers, pageMessages, pageSession, pageMachine;

        // sol menude bagli bilgisayarlar + secilen bilgisayarin sayfasi
        ListBox sideList;
        string machineId;
        Label mName, mHost, mState;
        Button mScreen, mFiles, mShell, mMsg, mSend;
        string menuTarget;

        // Uzaktan Baglanti sayfasi
        Label nameLabel, hostLabel;
        TextBox nameEdit;
        Panel nameEditRow;
        ComboBox modeBox, targetBox;
        Button connectBtn;
        Label connectInfo;
        CheckBox autostart;

        // Bilgisayarlar sayfasi
        ListView list;
        Button bScreen, bFiles, bShell, bMsg, bSend;
        ContextMenuStrip actions;

        // Mesajlar sayfasi
        ListBox convList;
        TextBox chatLog, chatInput;
        Label chatTitle;
        Button chatSend, chatFile;
        string chatPeer;
        readonly Dictionary<string, StringBuilder> history = new Dictionary<string, StringBuilder>();
        // Matrix mesajlasma (sunucuda kalici gecmis, cevrimdisi teslim)
        Matrix mx;
        ToastForm toast;
        readonly HashSet<string> mxSeen = new HashSet<string>();
        readonly HashSet<string> mxLoaded = new HashSet<string>();
        readonly Dictionary<string, int> unread = new Dictionary<string, int>();

        // oturumlar
        ISessionView viewer;
        Control viewerPage;
        IHostSession host;
        string pendingSid;
        Timer acceptTimer;
        int acceptLeft;
        bool fullscreen;
        FormWindowState fsState;

        readonly List<Peer> peers = new List<Peer>();
        readonly Dictionary<string, string> names = new Dictionary<string, string>();
        readonly Dictionary<string, Transfers> pushes = new Dictionary<string, Transfers>();

        public MainForm(Config c, bool hidden)
        {
            cfg = c; startHidden = hidden;
            Text = "AGFO Remote";
            Size = new Size(940, 620);
            MinimumSize = new Size(820, 540);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            Font = new Font("Segoe UI", 10f);
            Icon = SystemIcons.Application;

            // ust cubuk
            header = new Panel(); header.Dock = DockStyle.Top; header.Height = 50; header.BackColor = Ui.Head;
            Label title = new Label(); title.Text = "AGFO Remote"; title.ForeColor = Color.White; title.AutoSize = true;
            title.Font = new Font("Segoe UI", 13f, FontStyle.Bold); title.Location = new Point(18, 12);
            header.Controls.Add(title);

            // durum cubugu
            statusBar = new Panel(); statusBar.Dock = DockStyle.Bottom; statusBar.Height = 28; statusBar.BackColor = Ui.Side;
            statusDot = new Panel(); statusDot.Size = new Size(10, 10); statusDot.Location = new Point(14, 9); statusDot.BackColor = Ui.Orange;
            statusText = new Label(); statusText.AutoSize = true; statusText.Location = new Point(30, 5); statusText.ForeColor = Ui.Ink; statusText.Font = new Font("Segoe UI", 9f);
            versionText = new Label(); versionText.AutoSize = true; versionText.ForeColor = Ui.Dim; versionText.Font = new Font("Segoe UI", 9f);
            versionText.Text = "Sürüm " + Program.Version;
            statusBar.Controls.Add(statusDot); statusBar.Controls.Add(statusText); statusBar.Controls.Add(versionText);
            statusBar.Resize += delegate { versionText.Location = new Point(statusBar.Width - versionText.Width - 14, 5); };

            // sol menu
            side = new Panel(); side.Dock = DockStyle.Left; side.Width = 210; side.BackColor = Ui.Side; side.Padding = new Padding(8, 12, 8, 8);
            Label brand = new Label(); brand.Text = "AGFO Remote"; brand.Dock = DockStyle.Bottom; brand.Height = 46;
            brand.Font = new Font("Segoe UI", 14f, FontStyle.Bold); brand.ForeColor = Ui.Head; brand.TextAlign = ContentAlignment.MiddleLeft;
            brand.Padding = new Padding(10, 0, 0, 0);
            side.Controls.Add(brand);

            // icerik
            content = new Panel(); content.Dock = DockStyle.Fill; content.BackColor = Color.White;

            // izin istegi seridi (ayri pencere yerine)
            acceptBar = new Panel(); acceptBar.Dock = DockStyle.Top; acceptBar.Height = 58; acceptBar.BackColor = Color.FromArgb(255, 239, 233); acceptBar.Visible = false;
            acceptBar.Padding = new Padding(20, 13, 16, 13);
            acceptText = new Label(); acceptText.Dock = DockStyle.Fill; acceptText.ForeColor = Ui.Ink; acceptText.Font = new Font("Segoe UI", 10.5f, FontStyle.Bold);
            acceptText.TextAlign = ContentAlignment.MiddleLeft;
            FlowLayoutPanel acceptBtns = new FlowLayoutPanel(); acceptBtns.Dock = DockStyle.Right; acceptBtns.AutoSize = true; acceptBtns.WrapContents = false;
            acceptYes = Ui.Btn("İzin ver", Ui.Orange, 96); acceptYes.Click += delegate { Answer(true); };
            acceptNo = Ui.Btn("Reddet (40)", Ui.Violet, 110); acceptNo.Click += delegate { Answer(false); };
            acceptBtns.Controls.Add(acceptYes); acceptBtns.Controls.Add(acceptNo);
            acceptBar.Controls.Add(acceptText); acceptBar.Controls.Add(acceptBtns);

            pageHome = BuildHome();
            pageComputers = BuildComputers();
            pageMessages = BuildMessages();
            pageSession = new Panel(); pageSession.Dock = DockStyle.Fill; pageSession.BackColor = Color.White;
            pageMachine = BuildMachine();
            foreach (Control p in new Control[] { pageHome, pageComputers, pageMessages, pageSession, pageMachine }) { p.Visible = false; content.Controls.Add(p); }
            content.Controls.Add(acceptBar);

            navMachine = Nav("", pageMachine); navMachine.Visible = false;
            navSession = Nav("Oturum", pageSession); navSession.Visible = false;
            navMessages = Nav("Mesajlar", pageMessages);
            sideList = BuildSideList();
            side.Controls.Add(sideList);
            navComputers = Nav("Bilgisayarlar", pageComputers);
            navHome = Nav("Uzaktan Bağlantı", pageHome);
            // Dock=Top: sonra eklenen ustte durur -> Uzaktan Baglanti, Bilgisayarlar, Mesajlar, Oturum

            Controls.Add(content);
            Controls.Add(side);
            Controls.Add(statusBar);
            Controls.Add(header);

            tray = new NotifyIcon();
            tray.Icon = SystemIcons.Application; tray.Text = "AGFO Remote"; tray.Visible = true;
            ContextMenu menu = new ContextMenu();
            menu.MenuItems.Add("Aç", delegate { ShowMain(); });
            menu.MenuItems.Add("Çıkış", delegate { exiting = true; Close(); });
            tray.ContextMenu = menu;
            tray.DoubleClick += delegate { ShowMain(); };
            Program.ShowRequested += delegate { try { if (IsHandleCreated) BeginInvoke(new Action(ShowMain)); } catch { } };
            tray.BalloonTipClicked += delegate { ShowMain(); };

            hub = new Hub(cfg);
            hub.State += OnState;
            hub.Message += OnMessage;
            hub.Binary += OnBinary;
            SetStatus("Bağlanıyor…", false);
            Select(navHome);
            UpdateUi();
        }

        // ---------------- sol menu ----------------
        Button Nav(string text, Control page)
        {
            Button b = new Button();
            b.Text = "   " + text; b.TextAlign = ContentAlignment.MiddleLeft; b.Dock = DockStyle.Top; b.Height = 42;
            b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0; b.FlatAppearance.MouseOverBackColor = Color.FromArgb(232, 234, 248);
            b.BackColor = Ui.Side; b.ForeColor = Ui.Ink; b.Font = new Font("Segoe UI", 10.5f); b.Cursor = Cursors.Hand;
            b.Tag = page; b.Margin = new Padding(0, 0, 0, 4);
            b.Click += delegate { Select(b); };
            b.Paint += delegate (object s, PaintEventArgs e)
            {
                if (b.BackColor == Color.White) using (SolidBrush br = new SolidBrush(Ui.Violet)) e.Graphics.FillRectangle(br, 0, 6, 4, b.Height - 12);
            };
            side.Controls.Add(b);
            navButtons.Add(b);
            return b;
        }

        void Select(Button b)
        {
            foreach (Button n in navButtons)
            {
                bool on = n == b;
                n.BackColor = on ? Color.White : Ui.Side;
                n.Font = new Font("Segoe UI", 10.5f, on ? FontStyle.Bold : FontStyle.Regular);
                ((Control)n.Tag).Visible = on;
            }
            if (b != navMachine && sideList != null && sideList.SelectedIndex >= 0) { sideList.ClearSelected(); machineId = null; }
            if (b == navMessages) { if (chatPeer != null) { unread.Remove(chatPeer); RefreshConvs(); } }
            if (b == navSession && viewerPage is ViewerForm) ((ViewerForm)viewerPage).FocusScreen();
            if (b == navSession && viewerPage is ShellForm) ((ShellForm)viewerPage).FocusInput();
        }

        Button Current() { foreach (Button n in navButtons) if (n.BackColor == Color.White) return n; return navHome; }

        // ---------------- Uzaktan Baglanti ----------------
        Control BuildHome()
        {
            TableLayoutPanel t = new TableLayoutPanel(); t.Dock = DockStyle.Fill; t.ColumnCount = 2; t.RowCount = 1;
            t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50)); t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            t.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            t.Padding = new Padding(28, 26, 28, 10); t.BackColor = Color.White;

            FlowLayoutPanel left = Column();
            left.Controls.Add(Ui.Title("Bu Bilgisayar"));
            Panel card = new Panel(); card.BackColor = Ui.Card; card.Size = new Size(300, 176); card.Margin = new Padding(0, 0, 0, 22);
            Label l1 = Ui.Small("Adı", true); l1.Location = new Point(18, 14); card.Controls.Add(l1);
            nameLabel = new Label(); nameLabel.AutoSize = true; nameLabel.Font = new Font("Segoe UI", 18f, FontStyle.Bold); nameLabel.ForeColor = Ui.Ink;
            nameLabel.Location = new Point(16, 36); card.Controls.Add(nameLabel);
            LinkLabel change = Ui.Link("Değiştir"); change.Location = new Point(18, 76); card.Controls.Add(change);
            nameEditRow = new Panel(); nameEditRow.Location = new Point(16, 36); nameEditRow.Size = new Size(270, 66); nameEditRow.Visible = false; nameEditRow.BackColor = Ui.Card;
            nameEdit = new TextBox(); nameEdit.MaxLength = 48; nameEdit.Font = new Font("Segoe UI", 11f); nameEdit.SetBounds(0, 4, 268, 28);
            Button save = Ui.Btn("Kaydet", Ui.Orange, 86); save.Location = new Point(0, 36); save.Margin = new Padding(0);
            nameEdit.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; SaveName(); } else if (e.KeyCode == Keys.Escape) nameEditRow.Visible = false; };
            save.Click += delegate { SaveName(); };
            nameEditRow.Controls.Add(nameEdit); nameEditRow.Controls.Add(save);
            card.Controls.Add(nameEditRow); nameEditRow.BringToFront();
            change.LinkClicked += delegate { nameEdit.Text = cfg.DeviceName; nameEditRow.Visible = true; nameEdit.Focus(); nameEdit.SelectAll(); };
            Label l2 = Ui.Small("Bilgisayar", true); l2.Location = new Point(18, 112); card.Controls.Add(l2);
            hostLabel = Ui.Small(Environment.MachineName + " · " + Environment.UserName, false); hostLabel.Location = new Point(18, 134); card.Controls.Add(hostLabel);
            left.Controls.Add(card);

            left.Controls.Add(Ui.Title("Gözetimsiz Erişim"));
            autostart = new CheckBox(); autostart.Text = "Windows ile başlat"; autostart.AutoSize = true; autostart.ForeColor = Ui.Ink;
            autostart.Checked = IsAutostart(); autostart.CheckedChanged += delegate { SetAutostart(autostart.Checked); };
            left.Controls.Add(autostart);

            FlowLayoutPanel right = Column();
            right.Controls.Add(Ui.Title("Uzak Bilgisayara Bağlan"));
            modeBox = new ComboBox(); modeBox.DropDownStyle = ComboBoxStyle.DropDownList; modeBox.Width = 300; modeBox.Font = new Font("Segoe UI", 10.5f);
            modeBox.Items.AddRange(new object[] { "Ekranı gör", "Dosyalara eriş", "Komut satırı" }); modeBox.SelectedIndex = 0;
            modeBox.Margin = new Padding(0, 0, 0, 10);
            right.Controls.Add(Ui.Small("Tür", true)); right.Controls.Add(modeBox);
            targetBox = new ComboBox(); targetBox.DropDownStyle = ComboBoxStyle.DropDownList; targetBox.Width = 300; targetBox.Font = new Font("Segoe UI", 10.5f);
            targetBox.Margin = new Padding(0, 0, 0, 16);
            targetBox.SelectedIndexChanged += delegate { UpdateUi(); };
            right.Controls.Add(Ui.Small("Bilgisayar", true)); right.Controls.Add(targetBox);
            connectBtn = Ui.Btn("Bağlan", Color.FromArgb(29, 120, 240), 160); connectBtn.Height = 44; connectBtn.Font = new Font("Segoe UI", 11.5f, FontStyle.Bold);
            connectBtn.Margin = new Padding(0, 0, 0, 8);
            connectBtn.Click += delegate
            {
                if (waitingSid != null) { hub.SendJson(Json.Make("t", "end")); return; }
                Peer p = targetBox.SelectedItem as PeerItem != null ? ((PeerItem)targetBox.SelectedItem).P : null;
                if (p != null) Request(p.Id, new[] { "screen", "files", "shell" }[Math.Max(0, modeBox.SelectedIndex)]);
            };
            right.Controls.Add(connectBtn);
            connectInfo = Ui.Small("", false); connectInfo.MaximumSize = new Size(320, 0); connectInfo.Margin = new Padding(0, 0, 0, 22);
            right.Controls.Add(connectInfo);
            right.Controls.Add(Ui.Title("Hızlı İşlemler"));
            LinkLabel qm = Ui.Link("Mesaj gönder"); qm.Margin = new Padding(0, 0, 0, 6);
            qm.LinkClicked += delegate { Peer p = TargetPeer(); if (p != null) OpenChat(p.Id, true); };
            LinkLabel qf = Ui.Link("Dosya gönder");
            qf.LinkClicked += delegate { Peer p = TargetPeer(); if (p != null) PickAndSend(p.Id); };
            right.Controls.Add(qm); right.Controls.Add(qf);

            t.Controls.Add(left, 0, 0); t.Controls.Add(right, 1, 0);
            return t;
        }

        static FlowLayoutPanel Column()
        {
            FlowLayoutPanel f = new FlowLayoutPanel(); f.Dock = DockStyle.Fill; f.FlowDirection = FlowDirection.TopDown; f.WrapContents = false;
            f.AutoScroll = true; f.BackColor = Color.White;
            return f;
        }

        class PeerItem
        {
            public Peer P;
            public override string ToString() { return P.Name + "  ·  " + P.Host + (P.Busy ? "  (oturumda)" : ""); }
        }

        Peer TargetPeer()
        {
            PeerItem it = targetBox.SelectedItem as PeerItem;
            if (it == null) { connectInfo.Text = "Önce bir bilgisayar seçin"; connectInfo.ForeColor = Ui.Orange; return null; }
            return it.P;
        }

        void SaveName()
        {
            string n = nameEdit.Text.Trim();
            nameEditRow.Visible = false;
            if (n.Length == 0 || n == cfg.DeviceName) return;
            cfg.DeviceName = n; cfg.SaveDevice(); ShowName();
            hub.SendJson(Json.Make("t", "rename", "name", n));
        }

        void ShowName() { nameLabel.Text = cfg.DeviceName; Text = "AGFO Remote — " + cfg.DeviceName; }

        // ---------------- Bilgisayarlar ----------------
        Control BuildComputers()
        {
            Panel p = new Panel(); p.Dock = DockStyle.Fill; p.BackColor = Color.White;
            Label hl; Panel head = Ui.PageHead("Bilgisayarlar", out hl);
            list = new ListView();
            list.View = View.Details; list.FullRowSelect = true; list.MultiSelect = false; list.HideSelection = false;
            list.HeaderStyle = ColumnHeaderStyle.Nonclickable; list.BorderStyle = BorderStyle.None;
            list.Dock = DockStyle.Fill; list.Font = new Font("Segoe UI", 10.5f);
            list.Columns.Add("Ad", 220); list.Columns.Add("Durum", 120); list.Columns.Add("Bilgisayar", 260);
            list.DoubleClick += delegate { string id = SelectedId(); if (id != null) Request(id, "screen"); };
            list.SelectedIndexChanged += delegate { UpdateUi(); };
            Panel listPad = new Panel(); listPad.Dock = DockStyle.Fill; listPad.Padding = new Padding(20, 0, 16, 0); listPad.Controls.Add(list);

            actions = new ContextMenuStrip(); actions.Font = new Font("Segoe UI", 10f);
            actions.Items.Add("Ekranı gör", null, delegate { Request(menuTarget, "screen"); });
            actions.Items.Add("Dosyalara eriş", null, delegate { Request(menuTarget, "files"); });
            actions.Items.Add("Komut satırı", null, delegate { Request(menuTarget, "shell"); });
            actions.Items.Add("Mesaj", null, delegate { OpenChat(menuTarget, true); });
            actions.Items.Add("Dosya gönder", null, delegate { PickAndSend(menuTarget); });
            actions.Opening += delegate (object s, System.ComponentModel.CancelEventArgs e)
            {
                if (menuTarget == null) { e.Cancel = true; return; }
                bool free = SessionFree();
                for (int i = 0; i < 3; i++) actions.Items[i].Enabled = free;
            };
            list.MouseUp += delegate (object s, MouseEventArgs e)
            {
                if (e.Button != MouseButtons.Right) return;
                ListViewItem it = list.GetItemAt(e.X, e.Y);
                if (it == null) return;
                it.Selected = true;
                menuTarget = SelectedId();
                if (menuTarget != null) actions.Show(list, e.Location);
            };

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 52; foot.BackColor = Ui.Side; foot.Padding = new Padding(20, 11, 16, 11);
            FlowLayoutPanel bar = new FlowLayoutPanel(); bar.Dock = DockStyle.Fill; bar.WrapContents = false;
            bScreen = Ui.Btn("Ekranı gör", Ui.Orange, 100); bScreen.Margin = new Padding(0, 0, 6, 0); bScreen.Click += delegate { Request(SelectedId(), "screen"); };
            bFiles = Ui.Btn("Dosyalar", Ui.Violet, 90); bFiles.Click += delegate { Request(SelectedId(), "files"); };
            bShell = Ui.Btn("Komut satırı", Ui.Violet, 110); bShell.Click += delegate { Request(SelectedId(), "shell"); };
            bMsg = Ui.Btn("Mesaj", Ui.Violet, 80); bMsg.Click += delegate { OpenChat(SelectedId(), true); };
            bSend = Ui.Btn("Dosya gönder", Ui.Violet, 116); bSend.Click += delegate { PickAndSend(SelectedId()); };
            bar.Controls.Add(bScreen); bar.Controls.Add(bFiles); bar.Controls.Add(bShell); bar.Controls.Add(bMsg); bar.Controls.Add(bSend);
            foot.Controls.Add(bar);

            p.Controls.Add(listPad); p.Controls.Add(foot); p.Controls.Add(head);
            return p;
        }

        string SelectedId()
        {
            if (list.SelectedItems.Count == 0) return null;
            Peer p = list.SelectedItems[0].Tag as Peer;
            return (p == null || p.Me || !p.Online) ? null : p.Id;
        }

        // ---------------- sol menude bagli bilgisayarlar ----------------
        ListBox BuildSideList()
        {
            ListBox lb = new ListBox(); lb.Dock = DockStyle.Top; lb.BorderStyle = BorderStyle.None; lb.BackColor = Ui.Side;
            lb.DrawMode = DrawMode.OwnerDrawFixed; lb.ItemHeight = 30; lb.IntegralHeight = false; lb.Height = 0;
            lb.Margin = new Padding(0, 0, 0, 6); lb.Cursor = Cursors.Hand;
            lb.DrawItem += delegate (object s, DrawItemEventArgs e)
            {
                if (e.Index < 0 || e.Index >= lb.Items.Count) return;
                Peer p = (Peer)lb.Items[e.Index];
                bool sel = (e.State & DrawItemState.Selected) != 0;
                using (SolidBrush bg = new SolidBrush(sel ? Color.White : Ui.Side)) e.Graphics.FillRectangle(bg, e.Bounds);
                if (sel) using (SolidBrush bar = new SolidBrush(Ui.Violet)) e.Graphics.FillRectangle(bar, e.Bounds.X, e.Bounds.Y + 6, 4, e.Bounds.Height - 12);
                e.Graphics.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
                using (SolidBrush dot = new SolidBrush(p.Busy ? Ui.Violet : Ui.Ok)) e.Graphics.FillEllipse(dot, e.Bounds.X + 30, e.Bounds.Y + 11, 9, 9);
                TextRenderer.DrawText(e.Graphics, p.Name, new Font("Segoe UI", 10f, sel ? FontStyle.Bold : FontStyle.Regular),
                    new Rectangle(e.Bounds.X + 46, e.Bounds.Y, e.Bounds.Width - 50, e.Bounds.Height), Ui.Ink,
                    TextFormatFlags.VerticalCenter | TextFormatFlags.Left | TextFormatFlags.EndEllipsis);
            };
            lb.MouseDown += delegate (object s, MouseEventArgs e)
            {
                int i = lb.IndexFromPoint(e.Location);
                if (i < 0 || i >= lb.Items.Count) return;
                Peer p = (Peer)lb.Items[i];
                lb.SelectedIndex = i;
                ShowMachine(p.Id);
                if (e.Button == MouseButtons.Right) { menuTarget = p.Id; actions.Show(lb, e.Location); }
            };
            return lb;
        }

        void RefreshSideList()
        {
            List<Peer> on = new List<Peer>();
            foreach (Peer p in peers) if (p.Online && !p.Me) on.Add(p);
            sideList.BeginUpdate();
            sideList.Items.Clear();
            foreach (Peer p in on) { sideList.Items.Add(p); if (p.Id == machineId && pageMachine.Visible) sideList.SelectedItem = p; }
            sideList.EndUpdate();
            sideList.Height = Math.Min(on.Count, 10) * sideList.ItemHeight + (on.Count > 0 ? 4 : 0);
            if (machineId != null) UpdateMachine();
        }

        Control BuildMachine()
        {
            Panel p = new Panel(); p.Dock = DockStyle.Fill; p.BackColor = Color.White; p.Padding = new Padding(28, 26, 28, 10);
            FlowLayoutPanel f = new FlowLayoutPanel(); f.Dock = DockStyle.Fill; f.FlowDirection = FlowDirection.TopDown; f.WrapContents = false; f.AutoScroll = true;
            mName = Ui.Title(""); mName.Font = new Font("Segoe UI", 20f, FontStyle.Bold); mName.Margin = new Padding(0, 0, 0, 2);
            mHost = Ui.Small("", false); mHost.Font = new Font("Segoe UI", 10.5f); mHost.Margin = new Padding(2, 0, 0, 4);
            mState = Ui.Small("", true); mState.Margin = new Padding(2, 0, 0, 24);
            f.Controls.Add(mName); f.Controls.Add(mHost); f.Controls.Add(mState);
            f.Controls.Add(Ui.Small("Uzaktan bağlantı (karşı taraftan izin istenir)", true));
            FlowLayoutPanel r1 = new FlowLayoutPanel(); r1.AutoSize = true; r1.WrapContents = false; r1.Margin = new Padding(0, 8, 0, 22);
            mScreen = Ui.Btn("Ekranı gör", Color.FromArgb(29, 120, 240), 150); mScreen.Height = 44; mScreen.Margin = new Padding(0, 0, 10, 0);
            mFiles = Ui.Btn("Dosyalara eriş", Ui.Violet, 150); mFiles.Height = 44; mFiles.Margin = new Padding(0, 0, 10, 0);
            mShell = Ui.Btn("Komut satırı", Ui.Violet, 150); mShell.Height = 44; mShell.Margin = new Padding(0);
            mScreen.Click += delegate { Request(machineId, "screen"); };
            mFiles.Click += delegate { Request(machineId, "files"); };
            mShell.Click += delegate { Request(machineId, "shell"); };
            r1.Controls.Add(mScreen); r1.Controls.Add(mFiles); r1.Controls.Add(mShell);
            f.Controls.Add(r1);
            f.Controls.Add(Ui.Small("İzinsiz", true));
            FlowLayoutPanel r2 = new FlowLayoutPanel(); r2.AutoSize = true; r2.WrapContents = false; r2.Margin = new Padding(0, 8, 0, 0);
            mMsg = Ui.Btn("Mesaj gönder", Ui.Orange, 150); mMsg.Height = 40; mMsg.Margin = new Padding(0, 0, 10, 0);
            mSend = Ui.Btn("Dosya gönder", Ui.Orange, 150); mSend.Height = 40; mSend.Margin = new Padding(0);
            mMsg.Click += delegate { OpenChat(machineId, true); };
            mSend.Click += delegate { PickAndSend(machineId); };
            r2.Controls.Add(mMsg); r2.Controls.Add(mSend);
            f.Controls.Add(r2);
            p.Controls.Add(f);
            return p;
        }

        void ShowMachine(string id)
        {
            machineId = id;
            UpdateMachine();
            Select(navMachine);
        }

        void UpdateMachine()
        {
            Peer p = null;
            foreach (Peer x in peers) if (x.Id == machineId) p = x;
            if (p == null) { mName.Text = NameOf(machineId); mHost.Text = ""; mState.Text = "Çevrimdışı"; mState.ForeColor = Ui.Dim; }
            else
            {
                mName.Text = p.Name; mHost.Text = p.Host;
                mState.Text = !p.Online ? "Çevrimdışı" : p.Busy ? "Oturumda" : "Çevrimiçi";
                mState.ForeColor = !p.Online ? Ui.Dim : p.Busy ? Ui.Violet : Ui.Ok;
            }
            bool on = p != null && p.Online, free = SessionFree() && on && !p.Busy;
            mScreen.Enabled = mFiles.Enabled = mShell.Enabled = free;
            mMsg.Enabled = mSend.Enabled = on;
        }

        // ---------------- Mesajlar ----------------
        Control BuildMessages()
        {
            Panel p = new Panel(); p.Dock = DockStyle.Fill; p.BackColor = Color.White;
            Label hl; Panel head = Ui.PageHead("Mesajlar", out hl);

            convList = new ListBox(); convList.Dock = DockStyle.Left; convList.Width = 210; convList.BorderStyle = BorderStyle.None;
            convList.BackColor = Ui.Card; convList.Font = new Font("Segoe UI", 10.5f); convList.IntegralHeight = false; convList.ItemHeight = 26;
            convList.DrawMode = DrawMode.OwnerDrawFixed;
            convList.DrawItem += delegate (object s, DrawItemEventArgs e)
            {
                if (e.Index < 0) return;
                Peer pr = (Peer)convList.Items[e.Index];
                bool sel = (e.State & DrawItemState.Selected) != 0;
                using (SolidBrush bg = new SolidBrush(sel ? Color.White : Ui.Card)) e.Graphics.FillRectangle(bg, e.Bounds);
                int n; unread.TryGetValue(pr.Id, out n);
                string txt = pr.Name + (n > 0 ? "  (" + n + ")" : "");
                TextRenderer.DrawText(e.Graphics, txt, new Font("Segoe UI", 10.5f, n > 0 || sel ? FontStyle.Bold : FontStyle.Regular),
                    new Rectangle(e.Bounds.X + 12, e.Bounds.Y, e.Bounds.Width - 12, e.Bounds.Height), pr.Online ? Ui.Ink : Ui.Dim,
                    TextFormatFlags.VerticalCenter | TextFormatFlags.Left | TextFormatFlags.EndEllipsis);
            };
            convList.SelectedIndexChanged += delegate { Peer pr = convList.SelectedItem as Peer; if (pr != null && pr.Id != chatPeer) ShowChat(pr.Id); };

            Panel chat = new Panel(); chat.Dock = DockStyle.Fill; chat.Padding = new Padding(16, 0, 16, 0);
            chatTitle = Ui.Small("Bir bilgisayar seçin", true); chatTitle.Dock = DockStyle.Top; chatTitle.AutoSize = false; chatTitle.Height = 30;
            chatTitle.Font = new Font("Segoe UI", 11f, FontStyle.Bold);
            chatLog = new TextBox(); chatLog.Multiline = true; chatLog.ReadOnly = true; chatLog.ScrollBars = ScrollBars.Vertical;
            chatLog.Dock = DockStyle.Fill; chatLog.BorderStyle = BorderStyle.None; chatLog.BackColor = Color.White; chatLog.Font = new Font("Segoe UI", 10.5f);
            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 52; foot.Padding = new Padding(0, 11, 0, 11);
            chatInput = new TextBox(); chatInput.Dock = DockStyle.Fill; chatInput.Font = new Font("Segoe UI", 11f);
            chatInput.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; SendChat(); } };
            FlowLayoutPanel bar = new FlowLayoutPanel(); bar.Dock = DockStyle.Right; bar.AutoSize = true; bar.WrapContents = false;
            chatSend = Ui.Btn("Gönder", Ui.Orange, 90); chatSend.Click += delegate { SendChat(); };
            chatFile = Ui.Btn("Dosya gönder", Ui.Violet, 116); chatFile.Click += delegate { if (chatPeer != null) PickAndSend(chatPeer); };
            bar.Controls.Add(chatSend); bar.Controls.Add(chatFile);
            Panel inPad = new Panel(); inPad.Dock = DockStyle.Fill; inPad.Padding = new Padding(0, 2, 6, 0); inPad.Controls.Add(chatInput);
            foot.Controls.Add(inPad); foot.Controls.Add(bar);
            chat.Controls.Add(chatLog); chat.Controls.Add(foot); chat.Controls.Add(chatTitle);

            p.Controls.Add(chat); p.Controls.Add(convList); p.Controls.Add(head);
            return p;
        }

        void OpenChat(string id, bool focus)
        {
            if (string.IsNullOrEmpty(id)) return;
            ShowChat(id);
            if (focus) { Select(navMessages); chatInput.Focus(); }
        }

        void ShowChat(string id)
        {
            chatPeer = id;
            if (pageMessages.Visible) unread.Remove(id);
            LoadHistory(id);
            StringBuilder sb; history.TryGetValue(id, out sb);
            chatTitle.Text = NameOf(id);
            chatLog.Text = sb == null ? "" : sb.ToString();
            chatLog.SelectionStart = chatLog.TextLength; chatLog.ScrollToCaret();
            RefreshConvs();
            UpdateUi();
        }

        void AddLine(string id, string line) { AddLine(id, line, DateTime.Now.ToString("HH:mm"), true); }

        void AddLine(string id, string line, string time, bool count)
        {
            StringBuilder sb;
            if (!history.TryGetValue(id, out sb)) { sb = new StringBuilder(); history[id] = sb; }
            string l = (sb.Length > 0 ? "\r\n" : "") + time + "  " + line;
            sb.Append(l);
            bool visible = chatPeer == id && pageMessages.Visible && Visible && WindowState != FormWindowState.Minimized;
            if (chatPeer == id) chatLog.AppendText(l);
            if (count && !visible && !line.StartsWith("Siz:")) { int n; unread.TryGetValue(id, out n); unread[id] = n + 1; }
            RefreshConvs();
        }

        void SendChat()
        {
            if (chatPeer == null) return;
            string t = chatInput.Text.Trim();
            if (t.Length == 0) return;
            SendTo(chatPeer, t);
            chatInput.Clear();
        }

        void SendTo(string peer, string t)
        {
            if (peer == null || t.Length == 0) return;
            if (mx != null)
            {
                string txn = mx.NewTxn();
                mxSeen.Add(txn);
                mx.Send(peer, t, txn, delegate (string err) { AddLine(peer, "· gönderilemedi: " + err); });
            }
            else hub.SendJson(Json.Make("t", "msg", "to", peer, "text", t));
            AddLine(peer, "Siz: " + t.Replace("\n", "\r\n    "));
        }

        void RefreshConvs()
        {
            string sel = chatPeer;
            List<Peer> items = new List<Peer>();
            foreach (Peer p in peers) if (!p.Me && (p.Online || history.ContainsKey(p.Id))) items.Add(p);
            foreach (string id in history.Keys)
            {
                bool found = false; foreach (Peer p in items) if (p.Id == id) found = true;
                if (!found) items.Add(new Peer { Id = id, Name = NameOf(id), Host = "", Online = false });
            }
            convList.BeginUpdate();
            convList.Items.Clear();
            foreach (Peer p in items) { convList.Items.Add(p); if (p.Id == sel) convList.SelectedItem = p; }
            convList.EndUpdate();
            int total = 0; foreach (int n in unread.Values) total += n;
            navMessages.Text = "   Mesajlar" + (total > 0 ? "  (" + total + ")" : "");
            bool canSend = chatPeer != null && (IsOnline(chatPeer) || mx != null);
            chatSend.Enabled = canSend; chatFile.Enabled = canSend; chatInput.Enabled = chatPeer != null;
        }

        bool IsOnline(string id) { foreach (Peer p in peers) if (p.Id == id) return p.Online; return false; }

        // Sag alt kosede bildirim (sohbet zaten acik ve pencere ondeyse gosterilmez)
        void Notify(string peer, string from, string text, bool canReply)
        {
            bool looking = Visible && WindowState != FormWindowState.Minimized && ContainsFocus && pageMessages.Visible && chatPeer == peer;
            if (looking) return;
            if (toast == null || toast.IsDisposed)
            {
                toast = new ToastForm();
                toast.Reply += delegate (string p, string t) { SendTo(p, t); };
                toast.OpenChat += delegate (string p) { ShowMain(); OpenChat(p, true); };
            }
            toast.ShowMessage(peer, from, text, canReply);
            if (!ContainsFocus) { try { Native.FlashWindow(Handle, true); } catch { } }
        }

        // Matrix'ten gelen mesaj (canli ya da cevrimdisiyken birikmis)
        // Matrix kimligi kucuk harflidir; listedeki bilgisayar kimligine harften bagimsiz esle
        string ResolvePeer(string id)
        {
            if (id == null) return null;
            foreach (Peer p in peers) if (string.Equals(p.Id, id, StringComparison.OrdinalIgnoreCase)) return p.Id;
            foreach (string k in names.Keys) if (string.Equals(k, id, StringComparison.OrdinalIgnoreCase)) return k;
            return id;
        }

        void OnMx(MxMessage m)
        {
            m.Peer = ResolvePeer(m.Peer);
            if ((m.EventId.Length > 0 && mxSeen.Contains(m.EventId)) || (m.TxnId.Length > 0 && mxSeen.Contains(m.TxnId))) { if (m.EventId.Length > 0) mxSeen.Add(m.EventId); return; }
            if (m.EventId.Length > 0) mxSeen.Add(m.EventId);
            string who = m.FromMe ? "Siz" : NameOf(m.Peer);
            AddLine(m.Peer, who + ": " + m.Body.Replace("\n", "\r\n    "), Matrix.Time(m.Ts), m.Live);
            if (m.Live && !m.FromMe)
            {
                SystemSounds.Asterisk.Play();
                if (chatPeer == null) ShowChat(m.Peer);
                Notify(m.Peer, NameOf(m.Peer), m.Body, true);
            }
        }

        // Sunucudaki gecmisi bir kez yukle; sohbeti sunucudaki sirayla yeniden kur
        void LoadHistory(string id)
        {
            if (mx == null || id == null || mxLoaded.Contains(id)) return;
            mxLoaded.Add(id);
            mx.History(id, delegate (List<MxMessage> list)
            {
                if (list.Count == 0) return;
                StringBuilder sb = new StringBuilder();
                foreach (MxMessage m in list)
                {
                    if (m.EventId.Length > 0) mxSeen.Add(m.EventId);
                    if (m.TxnId.Length > 0) mxSeen.Add(m.TxnId);
                    sb.Append((sb.Length > 0 ? "\r\n" : "") + Matrix.Time(m.Ts) + "  " + (m.FromMe ? "Siz" : NameOf(id)) + ": " + m.Body.Replace("\n", "\r\n    "));
                }
                StringBuilder old; history.TryGetValue(id, out old);
                // gecmisten sonra eklenmis yerel satirlari (gonderilemedi notlari, dosya bildirimleri) koru
                if (old != null) foreach (string line in old.ToString().Split(new[] { "\r\n" }, StringSplitOptions.None)) if (line.Contains("  · ")) sb.Append("\r\n" + line);
                history[id] = sb;
                if (chatPeer == id) { chatLog.Text = sb.ToString(); chatLog.SelectionStart = chatLog.TextLength; chatLog.ScrollToCaret(); }
                RefreshConvs();
            });
        }

        // ---------------- yasam dongusu ----------------
        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            if (string.IsNullOrEmpty(cfg.DeviceName)) { cfg.DeviceName = Config.DefaultName(); cfg.SaveDevice(); }
            ShowName();
            hub.Start();
            if (startHidden) BeginInvoke((MethodInvoker)delegate { Hide(); });
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!exiting && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                if (fullscreen) ToggleFullscreen();
                Hide();
                tray.ShowBalloonTip(3000, "AGFO Remote", "Arka planda çalışmaya devam ediyor.", ToolTipIcon.Info);
                return;
            }
            if (host != null) host.Stop();
            hub.Stop();
            tray.Visible = false;
            base.OnFormClosing(e);
        }

        void ShowMain()
        {
            Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            try { Native.SetForegroundWindow(Handle); } catch { }
        }

        void SetStatus(string s, bool ok)
        {
            statusText.Text = s;
            statusDot.BackColor = ok ? Ui.Ok : Ui.Orange;
        }

        void Info(string s, bool bad)
        {
            connectInfo.Text = s; connectInfo.ForeColor = bad ? Ui.Orange : Ui.Dim;
            SetStatus(s, !bad && connected);
        }

        void OnState(bool up, string msg)
        {
            connected = up;
            if (up) SetStatus("Bağlantıya hazır (güvenli bağlantı)", true);
            else SetStatus("Sunucuya bağlanılamıyor · yeniden deneniyor", false);
            tray.Text = up ? "AGFO Remote · bağlı" : "AGFO Remote · bağlantı yok";
            if (!up) { EndViewer("bağlantı koptu"); EndHost(); HideAccept(); waitingSid = null; UpdateUi(); }
        }

        void OnMessage(Dictionary<string, object> m)
        {
            string t = Json.Str(m, "t");
            switch (t)
            {
                case "welcome":
                    myId = Json.Str(Json.Obj(m, "me"), "id");
                    latest = Json.Str(m, "cv");
                    if (m.ContainsKey("direct")) hub.SetDirect(Json.Str(m, "direct"));
                    Updater.Log("baglandi, surum " + Program.Version + ", sunucudaki " + latest);
                    TryUpdate();
                    break;
                case "peers": FillPeers(m); break;
                case "error": Info(Json.Str(m, "msg"), true); break;
                case "waiting":
                    waitingSid = Json.Str(m, "sid");
                    Info(Json.Str(Json.Obj(m, "to"), "name") + " izin veriyor mu? Bekleniyor…", false);
                    UpdateUi();
                    break;
                case "answer":
                    {
                        waitingSid = null;
                        if (!Json.Bool(m, "ok")) { Info(Json.Str(m, "msg"), true); UpdateUi(); break; }
                        Info("", false); SetStatus("Oturum açık", true);
                        OpenSession(Json.Str(m, "kind"), Json.Str(m, "sid"), Json.Str(Json.Obj(m, "peer"), "name"));
                        break;
                    }
                case "incoming":
                    {
                        Dictionary<string, object> fr = Json.Obj(m, "from");
                        if (Json.Bool(fr, "verified") && Trust.Has(Json.Str(fr, "id"))) { hub.SendJson(Json.Make("t", "answer", "sid", Json.Str(m, "sid"), "accept", true)); break; }
                        Incoming(Json.Str(m, "sid"), Json.Str(fr, "name"), Json.Str(m, "kind"));
                        break;
                    }
                case "start":
                    {
                        EndHost();
                        string pn = Json.Str(Json.Obj(m, "peer"), "name"), kind = Json.Str(m, "kind");
                        if (kind == "files") host = new FileHost(hub, pn);
                        else if (kind == "shell") host = new ShellHost(hub, pn);
                        else host = new HostSession(hub, Json.Str(m, "sid"), pn, Json.Bool(Json.Obj(m, "peer"), "verified") && Trust.Has(Json.Str(Json.Obj(m, "peer"), "id")));
                        host.Start();
                        SetStatus(pn + (kind == "files" ? " dosyalarınıza erişiyor" : kind == "shell" ? " komut satırınızı kullanıyor" : " ekranınızı görüyor"), true);
                        UpdateUi();
                        break;
                    }
                case "mx":
                    {
                        string tok = Json.Str(m, "token");
                        if (mx != null && mx.Token == tok) break;
                        if (mx != null) mx.Stop();
                        mx = new Matrix(Json.Str(m, "hs"), Json.Str(m, "user"), tok, Json.Str(m, "server"));
                        mx.Message += OnMx;
                        mx.Online += delegate (bool on) { Updater.Log("matrix " + (on ? "bagli" : "bagli degil")); RefreshConvs(); };
                        mx.Start();
                        mxLoaded.Clear();
                        if (chatPeer != null) LoadHistory(chatPeer);
                        break;
                    }
                case "in": case "ack": case "op": if (host != null) host.OnMessage(m); break;
                case "opr": if (viewer != null) viewer.OnReply(m); break;
                case "msg":
                    {
                        Dictionary<string, object> from = Json.Obj(m, "from");
                        string id = Json.Str(from, "id"), nm = Json.Str(from, "name");
                        if (id.Length == 0) break;
                        names[id] = nm;
                        AddLine(id, nm + ": " + Json.Str(m, "text").Replace("\n", "\r\n    "));
                        if (chatPeer == null) ShowChat(id);
                        if (chatPeer == id && pageMessages.Visible) chatLog.SelectionStart = chatLog.TextLength;
                        SystemSounds.Asterisk.Play();
                        Notify(id, nm, Json.Str(m, "text"), true);
                        break;
                    }
                case "fx":
                    {
                        Dictionary<string, object> from = Json.Obj(m, "from");
                        names[Json.Str(from, "id")] = Json.Str(from, "name");
                        PushTx(Json.Str(from, "id")).Handle(m);
                        break;
                    }
                case "end":
                    {
                        string reason = Json.Str(m, "reason");
                        if (pendingSid != null) HideAccept();
                        if (waitingSid != null) { waitingSid = null; Info(reason, true); }
                        EndViewer(reason);
                        if (host != null) { EndHost(); tray.ShowBalloonTip(3000, "AGFO Remote", "Oturum bitti.", ToolTipIcon.Info); }
                        if (connected) SetStatus("Bağlantıya hazır (güvenli bağlantı)", true);
                        UpdateUi();
                        break;
                    }
            }
        }

        void OnBinary(byte[] data) { if (viewer != null) viewer.OnFrame(data); }

        bool SessionFree() { return waitingSid == null && viewer == null && host == null && pendingSid == null; }

        void Request(string id, string kind)
        {
            if (id == null) return;
            if (!SessionFree()) { Info("Önce açık oturumu bitirin", true); return; }
            hub.SendJson(Json.Make("t", "request", "to", id, "kind", kind));
        }

        // ---------------- oturum sayfasi ----------------
        void OpenSession(string kind, string sid, string peer)
        {
            EndViewer(null);
            Action end = delegate { hub.SendJson(Json.Make("t", "end")); EndViewer("bitirildi"); UpdateUi(); };
            Control page;
            if (kind == "files") { page = new FilesForm(hub, peer, end); navSession.Text = "   Dosyalar · " + peer; }
            else if (kind == "shell") { page = new ShellForm(hub, peer, end); navSession.Text = "   Komut satırı · " + peer; }
            else { page = new ViewerForm(hub, sid, peer, end, ToggleFullscreen); navSession.Text = "   Ekran · " + peer; }
            page.Dock = DockStyle.Fill;
            pageSession.Controls.Add(page);
            viewerPage = page; viewer = (ISessionView)page;
            navSession.Visible = true;
            ShowMain();
            Select(navSession);
            UpdateUi();
        }

        void EndViewer(string reason)
        {
            if (viewer == null) return;
            if (fullscreen) ToggleFullscreen();
            ISessionView v = viewer; Control page = viewerPage;
            viewer = null; viewerPage = null;
            bool wasCurrent = Current() == navSession;
            try { pageSession.Controls.Remove(page); } catch { }
            try { v.CloseByServer(reason); } catch { }
            navSession.Visible = false;
            if (wasCurrent) Select(navHome);
            if (!string.IsNullOrEmpty(reason)) Info("Oturum bitti: " + reason, false);
        }

        void EndHost() { if (host != null) { host.Stop(); host = null; } }

        void ToggleFullscreen()
        {
            fullscreen = !fullscreen;
            header.Visible = side.Visible = statusBar.Visible = !fullscreen;
            if (fullscreen) { fsState = WindowState; FormBorderStyle = FormBorderStyle.None; WindowState = FormWindowState.Normal; WindowState = FormWindowState.Maximized; }
            else { FormBorderStyle = FormBorderStyle.Sizable; WindowState = fsState; }
            ViewerForm vf = viewerPage as ViewerForm;
            if (vf != null) { vf.SetFullscreenText(fullscreen); vf.FocusScreen(); }
        }

        // ---------------- izin seridi ----------------
        void Incoming(string sid, string from, string kind)
        {
            HideAccept();
            pendingSid = sid;
            acceptText.Text = kind == "files" ? from + " dosyalarınıza erişmek istiyor." : kind == "shell" ? from + " komut satırınızı kullanmak istiyor." : from + " ekranınıza bağlanmak istiyor.";
            acceptLeft = 40; acceptNo.Text = "Reddet (40)";
            acceptBar.Visible = true;
            SystemSounds.Asterisk.Play();
            ShowMain();
            TopMost = true; TopMost = false;
            acceptTimer = new Timer(); acceptTimer.Interval = 1000;
            acceptTimer.Tick += delegate { acceptLeft--; acceptNo.Text = "Reddet (" + acceptLeft + ")"; if (acceptLeft <= 0) Answer(false); };
            acceptTimer.Start();
            UpdateUi();
        }

        void Answer(bool accept)
        {
            if (pendingSid == null) return;
            hub.SendJson(Json.Make("t", "answer", "sid", pendingSid, "accept", accept));
            HideAccept();
        }

        void HideAccept()
        {
            pendingSid = null;
            if (acceptTimer != null) { acceptTimer.Stop(); acceptTimer.Dispose(); acceptTimer = null; }
            acceptBar.Visible = false;
            UpdateUi();
        }

        // ---------------- liste ----------------
        void FillPeers(Dictionary<string, object> m)
        {
            peers.Clear();
            foreach (object o in Ui.Arr(m, "peers"))
            {
                Dictionary<string, object> d = o as Dictionary<string, object>;
                if (d == null) continue;
                Peer p = new Peer { Id = Json.Str(d, "id"), Name = Json.Str(d, "name"), Host = Json.Str(d, "host"), Online = Json.Bool(d, "online"), Busy = Json.Bool(d, "busy") };
                p.Me = p.Id == myId;
                names[p.Id] = p.Name;
                peers.Add(p);
            }

            string sel = list.SelectedItems.Count > 0 ? ((Peer)list.SelectedItems[0].Tag).Id : null;
            list.BeginUpdate(); list.Items.Clear();
            foreach (Peer p in peers)
            {
                ListViewItem it = new ListViewItem(p.Name + (p.Me ? " (siz)" : ""));
                it.SubItems.Add(p.Me ? "Bu bilgisayar" : (!p.Online ? "Çevrimdışı" : (p.Busy ? "Oturumda" : "Çevrimiçi")));
                it.SubItems.Add(p.Host);
                it.Tag = p;
                it.ForeColor = p.Me ? Ui.Dim : (p.Online ? (p.Busy ? Ui.Violet : Ui.Ok) : Ui.Dim);
                if (p.Online && !p.Me) it.Font = new Font(list.Font, FontStyle.Bold);
                list.Items.Add(it);
                if (p.Id == sel) it.Selected = true;
            }
            list.EndUpdate();

            string tsel = targetBox.SelectedItem is PeerItem ? ((PeerItem)targetBox.SelectedItem).P.Id : null;
            targetBox.BeginUpdate(); targetBox.Items.Clear();
            foreach (Peer p in peers)
            {
                if (p.Me || !p.Online) continue;
                PeerItem pi = new PeerItem { P = p };
                targetBox.Items.Add(pi);
                if (p.Id == tsel) targetBox.SelectedItem = pi;
            }
            if (targetBox.SelectedIndex < 0 && targetBox.Items.Count == 1) targetBox.SelectedIndex = 0;
            targetBox.EndUpdate();

            RefreshConvs();
            RefreshSideList();
            UpdateUi();
        }

        void UpdateUi()
        {
            if (connectBtn == null) return;
            bool free = SessionFree();
            if (waitingSid != null) { connectBtn.Text = "Vazgeç"; connectBtn.Tag = Ui.Violet; connectBtn.Enabled = true; connectBtn.BackColor = Ui.Violet; }
            else
            {
                connectBtn.Text = "Bağlan"; connectBtn.Tag = Color.FromArgb(29, 120, 240);
                connectBtn.Enabled = free && targetBox.SelectedItem != null && connected;
                connectBtn.BackColor = connectBtn.Enabled ? (Color)connectBtn.Tag : Ui.Disabled;
            }
            bool sel = SelectedId() != null;
            bScreen.Enabled = bFiles.Enabled = bShell.Enabled = sel && free;
            bMsg.Enabled = bSend.Enabled = sel;
            if (machineId != null && mScreen != null) UpdateMachine();
        }

        string NameOf(string id) { string n; return names.TryGetValue(id ?? "", out n) ? n : "Bilgisayar"; }

        // ---------------- izinsiz dosya gonderme ----------------
        Transfers PushTx(string id)
        {
            Transfers t;
            if (pushes.TryGetValue(id, out t)) return t;
            t = new Transfers(delegate (Dictionary<string, object> m) { m["t"] = "fx"; m["to"] = id; return hub.SendJson(m); },
                delegate (Dictionary<string, object> m) { return Path.Combine(Transfers.DownloadDir(), Transfers.SafeName(Json.Str(m, "name"))); });
            DateTime last = DateTime.MinValue;
            t.Progress += delegate (string fid, string name, bool inc, long done, long total)
            {
                if ((DateTime.Now - last).TotalMilliseconds < 400 && done < total) return;
                last = DateTime.Now;
                SetStatus((inc ? NameOf(id) + " dosya gönderiyor: " : "Gönderiliyor: ") + name + "  " + Transfers.Size(done) + " / " + Transfers.Size(total), true);
            };
            t.Finished += delegate (string fid, string name, bool inc, string path, string err)
            {
                string line = err != null ? name + ": " + err : (inc ? NameOf(id) + " dosya gönderdi: " + path : "Gönderildi: " + name);
                SetStatus(line, err == null);
                AddLine(id, "· " + line);
                if (inc && err == null) { SystemSounds.Asterisk.Play(); Notify(id, NameOf(id), "Dosya gönderdi: " + name + "\n" + Path.GetDirectoryName(path), false); }
            };
            pushes[id] = t;
            return t;
        }

        void PickAndSend(string id)
        {
            if (id == null) return;
            using (System.Windows.Forms.OpenFileDialog d = new System.Windows.Forms.OpenFileDialog())
            {
                d.Multiselect = true; d.Title = NameOf(id) + " · dosya gönder";
                if (d.ShowDialog(this) != DialogResult.OK) return;
                Transfers t = PushTx(id);
                foreach (string f in d.FileNames)
                {
                    try { t.SendFile(f, null, null); }
                    catch (Exception ex) { SetStatus(Path.GetFileName(f) + ": " + ex.Message, false); }
                }
            }
        }

        // ---------------- otomatik guncelleme ----------------
        string latest = "";
        Timer updTimer;
        void TryUpdate()
        {
            if (!Updater.ShouldRun(latest)) return;
            bool moving = false;
            foreach (Transfers t in pushes.Values) if (t.Busy) moving = true;
            if (!SessionFree() || moving)
            {
                string why = moving ? "dosya aktarımı sürüyor" : (host != null || viewer != null) ? "oturum açık" : "bağlantı isteği bekliyor";
                Updater.Log("guncelleme ertelendi (" + latest + "): " + why);
                versionText.Text = "Sürüm " + Program.Version + " · " + latest + " bekliyor (" + why + ")";
                if (updTimer == null)
                {
                    updTimer = new Timer(); updTimer.Interval = 60000;
                    updTimer.Tick += delegate { TryUpdate(); };
                    updTimer.Start();
                }
                return;
            }
            if (updTimer != null) { updTimer.Stop(); updTimer.Dispose(); updTimer = null; }
            versionText.Text = "Sürüm " + Program.Version + " · " + latest + " yükleniyor";
            bool hidden = !Visible;
            Updater.Start(cfg, latest, hidden,
                delegate (string msg) { BeginInvoke((MethodInvoker)delegate { SetStatus(msg, true); }); },
                delegate () { BeginInvoke((MethodInvoker)delegate { exiting = true; Close(); }); },
                delegate (string err) { BeginInvoke((MethodInvoker)delegate { SetStatus(err, false); }); });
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
}
