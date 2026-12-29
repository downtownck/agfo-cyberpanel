// AGFO Remote istemcisi - yeni ana pencere (WPF). Domain Center gorunumu: solda lacivert-mor menu,
// ustte ince renkli cizgi, beyaz kartlar, renkli istatistik kartlari. Islevler klasik pencereyle (MainForm) ayni.
using System;
using System.Collections.Generic;
using System.IO;
using System.Media;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Shell;
using System.Windows.Threading;
using Microsoft.Win32;

namespace AgfoRemote
{
    internal partial class MainWindow : Window
    {
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string RunName = "AGFORemote";

        class Peer { public string Id, Name, Host; public bool Online, Busy, Me; }
        class ChatItem { public string Time, Who, Text; public bool Me, Note; }

        readonly Config cfg;
        readonly Hub hub;
        readonly System.Windows.Forms.NotifyIcon tray;
        bool exiting, connected;
        string myId = "";
        string waitingSid;
        public bool Rendered, FailedEarly;

        // yerlesim
        readonly Grid root, pageHost;
        readonly Border side, topLine, topBar, statusBar, acceptBar;
        readonly TextBlock pageTitle, statusText, versionText, acceptText, sideName, sideState;
        readonly System.Windows.Shapes.Ellipse statusDot, sideDot;
        readonly Pill acceptYes, acceptNo;
        Pill acceptAlways;
        string pendingFrom;
        readonly Pill maxBtn;
        readonly Dictionary<string, FrameworkElement> pages = new Dictionary<string, FrameworkElement>();
        readonly Dictionary<string, NavItem> navs = new Dictionary<string, NavItem>();
        readonly StackPanel sideMachines;
        string page = "home";

        // Uzaktan Baglanti
        TextBlock statName, statNameSub, statOnline, statOnlineSub, statConn, statConnSub;
        TextBlock nameValue, connectInfo;
        Field nameEdit;
        FrameworkElement nameShow, nameEditRow;
        readonly Pill[] modeChips = new Pill[3];
        int mode;
        StackPanel targetList;
        string targetId;
        Pill connectBtn, quickMsg, quickFile;
        Toggle autostart;

        // Bilgisayarlar
        StackPanel compList;
        TextBlock compCount;

        // bilgisayar sayfasi
        string machineId;
        TextBlock mName, mHost;
        Border mBadgeHost;
        Tile mScreen, mFiles, mShell, mMsg, mSend, mCall;
        Toggle mTrust;
        TextBlock mTrustSub;

        // Mesajlar
        StackPanel convList, chatPanel;
        ScrollViewer chatScroll;
        TextBlock chatTitle, chatSub;
        Field chatInput;
        Pill chatSend, chatFile;
        FrameworkElement chatEmpty, chatBody;
        string chatPeer;
        readonly Dictionary<string, List<ChatItem>> history = new Dictionary<string, List<ChatItem>>();
        Matrix mx;
        ToastWindow toast;
        readonly HashSet<string> mxSeen = new HashSet<string>();
        readonly HashSet<string> mxLoaded = new HashSet<string>();
        readonly Dictionary<string, int> unread = new Dictionary<string, int>();

        // oturumlar
        ISessionView viewer;
        FrameworkElement viewerPage;
        ViewerForm viewerForm;
        IHostSession host;
        string pendingSid;
        DispatcherTimer acceptTimer;
        int acceptLeft;
        bool fullscreen;
        WindowState fsState; Rect fsBounds;

        readonly List<Peer> peers = new List<Peer>();
        readonly Dictionary<string, string> names = new Dictionary<string, string>();
        readonly Dictionary<string, Transfers> pushes = new Dictionary<string, Transfers>();

        public MainWindow(Config c, bool hidden)
        {
            cfg = c;
            Title = "AGFO Remote";
            Width = 1100; Height = 720; MinWidth = 920; MinHeight = 600;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            FontFamily = T.Font; FontSize = 14; Foreground = T.Ink;
            Background = T.Content;
            try { Icon = AppIcon.Image(); } catch { }
            UseLayoutRounding = true;
            TextOptions.SetTextFormattingMode(this, TextFormattingMode.Display);

            WindowChrome wc = new WindowChrome();
            wc.CaptionHeight = 0; wc.ResizeBorderThickness = new Thickness(6); wc.GlassFrameThickness = new Thickness(0);
            wc.CornerRadius = new CornerRadius(0); wc.UseAeroCaptionButtons = false;
            WindowChrome.SetWindowChrome(this, wc);

            root = new Grid();
            root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            root.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(250) });
            root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            topLine = new Border(); topLine.Height = 3; topLine.Background = T.TopLine;
            Grid.SetColumnSpan(topLine, 2); root.Children.Add(topLine);

            // ---- sol menu ----
            side = new Border(); side.Background = T.Side;
            Grid.SetRow(side, 1); root.Children.Add(side);
            DockPanel sd = new DockPanel(); sd.LastChildFill = true;
            side.Child = sd;

            StackPanel brand = new StackPanel(); brand.Orientation = Orientation.Horizontal; brand.Margin = new Thickness(20, 14, 16, 20);
            Border logo = new Border(); logo.Width = 30; logo.Height = 30; logo.CornerRadius = new CornerRadius(8); logo.Background = T.Hot; logo.Effect = T.Glow(0xff3d7f);
            TextBlock lg = T.Ic("", 15, Brushes.White); lg.HorizontalAlignment = HorizontalAlignment.Center; logo.Child = lg;
            brand.Children.Add(logo);
            TextBlock bt = T.Tx("AGFO Remote", 17, Brushes.White, true); bt.Margin = new Thickness(10, 0, 0, 1); bt.VerticalAlignment = VerticalAlignment.Center;
            brand.Children.Add(bt);
            sd.Children.Add(brand); DockPanel.SetDock(brand, Dock.Top);
            brand.Background = Brushes.Transparent; brand.MouseLeftButtonDown += DragArea;

            // altta: bu bilgisayar + baglanti durumu
            Border me = new Border(); me.Margin = new Thickness(12, 8, 12, 14); me.Padding = new Thickness(12, 10, 12, 10);
            me.CornerRadius = new CornerRadius(10); me.Background = T.BA(26, 0xffffff);
            StackPanel mp = new StackPanel(); me.Child = mp;
            mp.Children.Add(T.Caps("Bu bilgisayar", T.SideDim));
            sideName = T.Tx("", 14.5, Brushes.White, true); mp.Children.Add(sideName);
            StackPanel st = new StackPanel(); st.Orientation = Orientation.Horizontal; st.Margin = new Thickness(0, 5, 0, 0);
            sideDot = T.Dot(T.Orange, 8); sideDot.Margin = new Thickness(0, 1, 7, 0);
            sideState = T.Tx("Bağlanıyor…", 12.5, T.SideFg, false);
            st.Children.Add(sideDot); st.Children.Add(sideState); mp.Children.Add(st);
            sd.Children.Add(me); DockPanel.SetDock(me, Dock.Bottom);

            ScrollViewer navScroll = new ScrollViewer(); navScroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
            StackPanel nav = new StackPanel(); nav.Margin = new Thickness(12, 0, 12, 0);
            navScroll.Content = nav;
            sd.Children.Add(navScroll);

            nav.Children.Add(Nav("home", "", "Uzaktan Bağlantı"));
            nav.Children.Add(Nav("computers", "", "Bilgisayarlar"));
            sideMachines = new StackPanel(); sideMachines.Margin = new Thickness(0, 0, 0, 4);
            nav.Children.Add(sideMachines);
            nav.Children.Add(Nav("messages", "", "Mesajlar"));
            NavItem nm = Nav("meet", "\uE716", "Toplantı"); nm.Visibility = Visibility.Collapsed;
            nav.Children.Add(nm);
            NavItem nt = Nav("tasks", "\uE718", "Pano"); nt.Visibility = Visibility.Collapsed;
            nav.Children.Add(nt);
            NavItem ns = Nav("session", "", "Oturum"); ns.Visibility = Visibility.Collapsed;
            nav.Children.Add(ns);

            // ---- sag taraf ----
            DockPanel right = new DockPanel(); right.LastChildFill = true;
            Grid.SetRow(right, 1); Grid.SetColumn(right, 1); root.Children.Add(right);

            topBar = new Border(); topBar.Height = 52; topBar.Background = Brushes.White;
            topBar.BorderBrush = T.Line; topBar.BorderThickness = new Thickness(0, 0, 0, 1);
            DockPanel tb = new DockPanel(); topBar.Child = tb;
            StackPanel wb = new StackPanel(); wb.Orientation = Orientation.Horizontal; wb.VerticalAlignment = VerticalAlignment.Top;
            Pill minBtn = WinBtn(""); minBtn.Click += delegate { WindowState = WindowState.Minimized; };
            maxBtn = WinBtn(""); maxBtn.Click += delegate { WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized; };
            Pill closeBtn = WinBtn(""); closeBtn.Click += delegate { Close(); };
            closeBtn.MouseEnter += delegate { closeBtn.Background = T.Coral; ((TextBlock)((StackPanel)closeBtn.Child).Children[0]).Foreground = Brushes.White; };
            closeBtn.MouseLeave += delegate { closeBtn.Background = Brushes.Transparent; ((TextBlock)((StackPanel)closeBtn.Child).Children[0]).Foreground = T.Dim; };
            wb.Children.Add(minBtn); wb.Children.Add(maxBtn); wb.Children.Add(closeBtn);
            tb.Children.Add(wb); DockPanel.SetDock(wb, Dock.Right);
            pageTitle = T.Tx("", 18, T.Ink, true); pageTitle.VerticalAlignment = VerticalAlignment.Center; pageTitle.Margin = new Thickness(28, 0, 0, 2);
            tb.Children.Add(pageTitle);
            right.Children.Add(topBar); DockPanel.SetDock(topBar, Dock.Top);
            topBar.MouseLeftButtonDown += DragArea;

            // izin istegi seridi
            acceptBar = new Border(); acceptBar.Visibility = Visibility.Collapsed; acceptBar.Background = T.B(0xfff1ec);
            acceptBar.BorderBrush = T.BA(90, 0xff5f3d); acceptBar.BorderThickness = new Thickness(0, 0, 0, 1); acceptBar.Padding = new Thickness(28, 12, 24, 12);
            DockPanel ab = new DockPanel(); acceptBar.Child = ab;
            StackPanel abtn = new StackPanel(); abtn.Orientation = Orientation.Horizontal;
            acceptYes = new Pill("İzin ver", "", "hot"); acceptYes.Click += delegate { Answer(true); };
            acceptNo = new Pill("Reddet (40)", null, "outline"); acceptNo.Margin = new Thickness(8, 0, 0, 0); acceptNo.Click += delegate { Answer(false); };
            acceptAlways = new Pill("Her zaman izin ver", null, "outline"); acceptAlways.Margin = new Thickness(8, 0, 0, 0);
            acceptAlways.ToolTip = "Bu bilgisayar bundan sonra izin sormadan bağlanır";
            acceptAlways.Click += delegate { bool tr = pendingFrom != null; if (tr) { Trust.Set(pendingFrom, true); UpdateUi(); } Answer(true); if (tr) TrustChanged(true); };
            abtn.Children.Add(acceptYes); abtn.Children.Add(acceptAlways); abtn.Children.Add(acceptNo);
            ab.Children.Add(abtn); DockPanel.SetDock(abtn, Dock.Right);
            StackPanel at = new StackPanel(); at.Orientation = Orientation.Horizontal;
            TextBlock aic = T.Ic("", 18, T.Orange); aic.Margin = new Thickness(0, 0, 12, 0);
            acceptText = T.Tx("", 15, T.Ink, true); acceptText.VerticalAlignment = VerticalAlignment.Center;
            at.Children.Add(aic); at.Children.Add(acceptText);
            ab.Children.Add(at);
            right.Children.Add(acceptBar); DockPanel.SetDock(acceptBar, Dock.Top);

            // durum cubugu
            statusBar = new Border(); statusBar.Height = 32; statusBar.Background = Brushes.White;
            statusBar.BorderBrush = T.Line; statusBar.BorderThickness = new Thickness(0, 1, 0, 0); statusBar.Padding = new Thickness(28, 0, 20, 0);
            DockPanel sb = new DockPanel(); statusBar.Child = sb;
            versionText = T.Tx("Sürüm " + Program.Version, 12, T.Dim, false); versionText.VerticalAlignment = VerticalAlignment.Center;
            sb.Children.Add(versionText); DockPanel.SetDock(versionText, Dock.Right);
            statusDot = T.Dot(T.Orange, 8); statusDot.Margin = new Thickness(0, 1, 8, 0);
            sb.Children.Add(statusDot); DockPanel.SetDock(statusDot, Dock.Left);
            statusText = T.Tx("", 12.5, T.Text, false); statusText.VerticalAlignment = VerticalAlignment.Center;
            sb.Children.Add(statusText);
            right.Children.Add(statusBar); DockPanel.SetDock(statusBar, Dock.Bottom);

            pageHost = new Grid();
            right.Children.Add(pageHost);

            pages["home"] = BuildHome();
            pages["computers"] = BuildComputers();
            pages["messages"] = BuildMessages();
            pages["machine"] = BuildMachine();
            pages["meet"] = BuildMeet();
            LoadTasksAcc();
            pages["tasks"] = BuildTasks();
            Grid sess = new Grid(); sess.Background = T.Content; pages["session"] = sess;
            foreach (FrameworkElement p in pages.Values) { p.Visibility = Visibility.Collapsed; pageHost.Children.Add(p); }

            Content = root;

            StateChanged += delegate
            {
                if (!fullscreen) root.Margin = WindowState == WindowState.Maximized ? new Thickness(7) : new Thickness(0);
                maxBtn.Glyph = WindowState == WindowState.Maximized ? "" : "";
            };
            Deactivated += delegate { if (viewerForm != null) try { viewerForm.ReleaseKeys(); } catch { } };
            ContentRendered += delegate { Rendered = true; };

            tray = new System.Windows.Forms.NotifyIcon();
            try { tray.Icon = AppIcon.TrayIcon(); } catch { tray.Icon = System.Drawing.SystemIcons.Application; }
            tray.Text = "AGFO Remote"; tray.Visible = true;
            System.Windows.Forms.ContextMenu menu = new System.Windows.Forms.ContextMenu();
            menu.MenuItems.Add("Aç", delegate { ShowMain(); });
            menu.MenuItems.Add("Çıkış", delegate { ExitApp(); });
            tray.ContextMenu = menu;
            tray.DoubleClick += delegate { ShowMain(); };
            Program.ShowRequested += delegate { try { Dispatcher.BeginInvoke(new Action(ShowMain)); } catch { } };
            // guvenilir bilgisayari olan makinede yonetici modu (bir kez Windows onayi)
            Elevation.EnsureForTrust(hidden, false, ElevatedExit);
            tray.BalloonTipClicked += delegate { ShowMain(); if (tasksOpenOnBalloon) { tasksOpenOnBalloon = false; Go("tasks"); } };

            hub = new Hub(cfg);
            hub.State += OnState;
            hub.Message += OnMessage;
            hub.Binary += OnBinary;
            SetStatus("Bağlanıyor…", false);
            Go("home");

            if (string.IsNullOrEmpty(cfg.DeviceName)) { cfg.DeviceName = Config.DefaultName(); cfg.SaveDevice(); }
            ShowName();
            UpdateUi();
            if (!hidden) Show();
            hub.Start();
        }

        // ust cubuktan surukleme; cift tikla buyut/kucult
        void DragArea(object s, MouseButtonEventArgs e)
        {
            if (fullscreen) return;
            if (e.ClickCount == 2) { WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized; e.Handled = true; return; }
            if (WindowState == WindowState.Maximized)
            {
                // buyutulmusken suruklenince eski boyuta donup imlecin altinda kal
                Point p = e.GetPosition(this);
                double rx = p.X / ActualWidth;
                Point sp = PointToScreenDip(e);
                WindowState = WindowState.Normal;
                Left = sp.X - RestoreBounds.Width * rx; Top = sp.Y - 20;
            }
            try { DragMove(); } catch { }
        }

        Point PointToScreenDip(MouseButtonEventArgs e)
        {
            Point sp = PointToScreen(e.GetPosition(this));
            PresentationSource src = PresentationSource.FromVisual(this);
            if (src != null && src.CompositionTarget != null) sp = src.CompositionTarget.TransformFromDevice.Transform(sp);
            return sp;
        }

        Pill WinBtn(string glyph)
        {
            Pill p = new Pill(null, glyph, "ghost");
            p.Width = 46; p.Height = 36; p.CornerRadius = new CornerRadius(0); p.Padding = new Thickness(0);
            ((TextBlock)((StackPanel)p.Child).Children[0]).Foreground = T.Dim;
            ((TextBlock)((StackPanel)p.Child).Children[0]).FontSize = 10;
            p.VerticalAlignment = VerticalAlignment.Top;
            WindowChrome.SetIsHitTestVisibleInChrome(p, true);
            return p;
        }

        // ---------------- sol menu ----------------
        NavItem Nav(string key, string glyph, string text)
        {
            NavItem n = new NavItem(glyph, text);
            n.Click += delegate { Go(key); };
            navs[key] = n;
            return n;
        }

        static readonly Dictionary<string, string> Titles = new Dictionary<string, string>
        {
            { "home", "Uzaktan Bağlantı" }, { "computers", "Bilgisayarlar" }, { "messages", "Mesajlar" }, { "session", "Oturum" }, { "machine", "Bilgisayar" }, { "meet", "Toplantı" }, { "tasks", "Pano" }
        };

        void Go(string key)
        {
            page = key;
            foreach (KeyValuePair<string, FrameworkElement> p in pages) p.Value.Visibility = p.Key == key ? Visibility.Visible : Visibility.Collapsed;
            foreach (KeyValuePair<string, NavItem> n in navs) n.Value.Active = n.Key == key;
            string t; Titles.TryGetValue(key, out t);
            if (key == "session" && navs["session"].Label.Length > 0) t = navs["session"].Label;
            if (key == "machine") t = NameOf(machineId);
            pageTitle.Text = t ?? "";
            if (key != "machine") machineId = null;
            RefreshSideList();
            if (key == "messages" && chatPeer != null) { unread.Remove(chatPeer); RefreshConvs(); FocusLater(chatInput.Box); }
            if (key == "session") FocusSession();
            if (key == "tasks" && tasksAcc != null) LoadTasks(false);
            if (key == "tasks") EnsureWebPano();
        }

        void FocusLater(IInputElement e)
        {
            Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate { try { e.Focus(); Keyboard.Focus(e); } catch { } }));
        }

        void FocusSession()
        {
            Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate
            {
                try
                {
                    if (viewerForm != null) { viewerForm.FocusScreen(); }
                    else if (viewerPage is ShellPage) ((ShellPage)viewerPage).FocusInput();
                }
                catch { }
            }));
        }

        // ---------------- Uzaktan Baglanti ----------------
        FrameworkElement BuildHome()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);

            Grid stats = new Grid(); stats.Margin = new Thickness(0, 0, 0, 22);
            for (int i = 0; i < 3; i++) stats.ColumnDefinitions.Add(new ColumnDefinition());
            statName = T.Tx("", 24, Brushes.White, true); statNameSub = T.Tx(Environment.MachineName + " · " + Environment.UserName, 12, Brushes.White, false);
            statOnline = T.Tx("0", 24, Brushes.White, true); statOnlineSub = T.Tx("bilgisayar", 12, Brushes.White, false);
            statConn = T.Tx("Bekleniyor", 24, Brushes.White, true); statConnSub = T.Tx("", 12, Brushes.White, false);
            Border c1 = T.Stat("Bu bilgisayar", statName, statNameSub, T.Blue); c1.Margin = new Thickness(0, 0, 9, 0);
            Border c2 = T.Stat("Çevrimiçi", statOnline, statOnlineSub, T.Purple); c2.Margin = new Thickness(9, 0, 9, 0);
            Border c3 = T.Stat("Bağlantı", statConn, statConnSub, T.Green); c3.Margin = new Thickness(9, 0, 0, 0);
            Grid.SetColumn(c2, 1); Grid.SetColumn(c3, 2);
            stats.Children.Add(c1); stats.Children.Add(c2); stats.Children.Add(c3);
            s.Children.Add(stats);

            Grid two = new Grid();
            two.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(3, GridUnitType.Star) });
            two.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(2, GridUnitType.Star) });

            // Uzak bilgisayara baglan
            StackPanel cb = new StackPanel();
            cb.Children.Add(T.Caps("Tür", T.Dim));
            StackPanel chips = new StackPanel(); chips.Orientation = Orientation.Horizontal; chips.Margin = new Thickness(0, 0, 0, 18);
            string[] mt = { "Ekranı gör", "Dosyalar", "Komut satırı" };
            string[] mg = { "", "", "" };
            for (int i = 0; i < 3; i++)
            {
                int k = i;
                modeChips[i] = new Pill(mt[i], mg[i], "outline");
                modeChips[i].Margin = new Thickness(0, 0, 8, 0);
                modeChips[i].Click += delegate { mode = k; PaintModes(); };
                chips.Children.Add(modeChips[i]);
            }
            cb.Children.Add(chips);
            cb.Children.Add(T.Caps("Bilgisayar", T.Dim));
            targetList = new StackPanel(); targetList.Margin = new Thickness(-12, 0, -12, 16);
            cb.Children.Add(targetList);
            StackPanel act = new StackPanel(); act.Orientation = Orientation.Horizontal;
            connectBtn = new Pill("Bağlan", "", "hot"); connectBtn.Padding = new Thickness(26, 10, 26, 11); connectBtn.FontSizeText = 15;
            connectBtn.Click += delegate
            {
                if (waitingSid != null) { hub.SendJson(Json.Make("t", "end")); return; }
                if (targetId != null) Request(targetId, new[] { "screen", "files", "shell" }[mode]);
            };
            act.Children.Add(connectBtn);
            quickMsg = new Pill("Mesaj", "", "outline"); quickMsg.Margin = new Thickness(10, 0, 0, 0); quickMsg.VerticalAlignment = VerticalAlignment.Center;
            quickMsg.Click += delegate { if (targetId != null) OpenChat(targetId, true); };
            quickFile = new Pill("Dosya gönder", "", "outline"); quickFile.Margin = new Thickness(8, 0, 0, 0); quickFile.VerticalAlignment = VerticalAlignment.Center;
            quickFile.Click += delegate { if (targetId != null) PickAndSend(targetId); };
            act.Children.Add(quickMsg); act.Children.Add(quickFile);
            cb.Children.Add(act);
            connectInfo = T.Tx("", 13, T.Dim, false); connectInfo.Margin = new Thickness(0, 12, 0, 0); connectInfo.TextWrapping = TextWrapping.Wrap;
            cb.Children.Add(connectInfo);
            Border connectCard = T.Section("", "Uzak bilgisayara bağlan", T.Accent, cb, null);
            connectCard.Margin = new Thickness(0, 0, 9, 0); connectCard.VerticalAlignment = VerticalAlignment.Top;
            two.Children.Add(connectCard);
            PaintModes();

            // Bu bilgisayar
            StackPanel me = new StackPanel();
            me.Children.Add(T.Caps("Ad", T.Dim));
            DockPanel nshow = new DockPanel(); nshow.Margin = new Thickness(0, 0, 0, 18);
            Pill change = new Pill("Değiştir", "", "ghost"); change.Padding = new Thickness(8, 4, 8, 5);
            change.Click += delegate { nameEdit.Box.Text = cfg.DeviceName; nameShow.Visibility = Visibility.Collapsed; nameEditRow.Visibility = Visibility.Visible; FocusLater(nameEdit.Box); nameEdit.Box.SelectAll(); };
            nshow.Children.Add(change); DockPanel.SetDock(change, Dock.Right);
            nameValue = T.Tx("", 20, T.Ink, true); nameValue.VerticalAlignment = VerticalAlignment.Center;
            nshow.Children.Add(nameValue);
            nameShow = nshow; me.Children.Add(nshow);
            DockPanel nedit = new DockPanel(); nedit.Margin = new Thickness(0, 0, 0, 18); nedit.Visibility = Visibility.Collapsed;
            Pill save = new Pill("Kaydet", null, "blue"); save.Margin = new Thickness(8, 0, 0, 0); save.Click += delegate { SaveName(); };
            nedit.Children.Add(save); DockPanel.SetDock(save, Dock.Right);
            nameEdit = new Field("Bilgisayar adı"); nameEdit.Box.MaxLength = 48;
            nameEdit.Box.KeyDown += delegate (object o, KeyEventArgs e)
            {
                if (e.Key == Key.Enter) { e.Handled = true; SaveName(); }
                else if (e.Key == Key.Escape) { e.Handled = true; nameEditRow.Visibility = Visibility.Collapsed; nameShow.Visibility = Visibility.Visible; }
            };
            nedit.Children.Add(nameEdit);
            nameEditRow = nedit; me.Children.Add(nedit);
            me.Children.Add(T.Caps("Bilgisayar", T.Dim));
            TextBlock hostT = T.Tx(Environment.MachineName + " · " + Environment.UserName, 14, T.Text, false); hostT.Margin = new Thickness(0, 0, 0, 18);
            me.Children.Add(hostT);
            DockPanel auto = new DockPanel();
            autostart = new Toggle(IsAutostart()); autostart.Changed += delegate (bool on) { SetAutostart(on); };
            auto.Children.Add(autostart); DockPanel.SetDock(autostart, Dock.Right);
            TextBlock al = T.Tx("Windows ile başlat", 14, T.Ink, false); al.VerticalAlignment = VerticalAlignment.Center;
            auto.Children.Add(al);
            me.Children.Add(auto);
            Border meCard = T.Section("", "Bu bilgisayar", T.Violet, me, null);
            meCard.Margin = new Thickness(9, 0, 0, 0); meCard.VerticalAlignment = VerticalAlignment.Top;
            Grid.SetColumn(meCard, 1);
            two.Children.Add(meCard);
            s.Children.Add(two);
            return Scroll(s);
        }

        static ScrollViewer Scroll(UIElement e)
        {
            ScrollViewer sv = new ScrollViewer(); sv.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; sv.Content = e;
            sv.Background = T.Content;
            return sv;
        }

        void PaintModes() { for (int i = 0; i < 3; i++) modeChips[i].SetKind(i == mode ? "blue" : "outline"); }

        void RefreshTargets()
        {
            targetList.Children.Clear();
            bool found = false;
            foreach (Peer p in peers)
            {
                if (p.Me || !p.Online) continue;
                if (p.Id == targetId) found = true;
            }
            if (!found) targetId = null;
            int count = 0; string only = null;
            foreach (Peer p in peers) if (!p.Me && p.Online) { count++; only = p.Id; }
            if (targetId == null && count == 1) targetId = only;
            foreach (Peer p in peers)
            {
                if (p.Me || !p.Online) continue;
                Peer pp = p;
                DockPanel d = new DockPanel();
                bool sel = p.Id == targetId;
                Border radio = new Border(); radio.Width = 18; radio.Height = 18; radio.CornerRadius = new CornerRadius(9);
                radio.BorderThickness = new Thickness(sel ? 5 : 1.5); radio.BorderBrush = sel ? (Brush)T.Accent : T.Off; radio.Background = Brushes.White;
                radio.Margin = new Thickness(0, 0, 12, 0);
                d.Children.Add(radio); DockPanel.SetDock(radio, Dock.Left);
                if (p.Busy) { Border b = T.Badge("Oturumda", T.Violet, T.BA(26, 0x7a3cf0)); d.Children.Add(b); DockPanel.SetDock(b, Dock.Right); }
                StackPanel tx = new StackPanel();
                tx.Children.Add(T.Tx(p.Name, 14.5, T.Ink, true));
                tx.Children.Add(T.Tx(p.Host, 12.5, T.Dim, false));
                d.Children.Add(tx);
                Row r = new Row(d); r.Selected = sel;
                r.Click += delegate { targetId = pp.Id; RefreshTargets(); UpdateUi(); };
                r.DoubleClick += delegate { targetId = pp.Id; Request(pp.Id, new[] { "screen", "files", "shell" }[mode]); };
                r.RightClick += delegate { ShowActions(pp.Id, r); };
                targetList.Children.Add(r);
            }
            if (targetList.Children.Count == 0)
            {
                TextBlock e = T.Tx("Çevrimiçi bilgisayar yok", 14, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4);
                targetList.Children.Add(e);
            }
        }

        void SaveName()
        {
            string n = nameEdit.Box.Text.Trim();
            nameEditRow.Visibility = Visibility.Collapsed; nameShow.Visibility = Visibility.Visible;
            if (n.Length == 0 || n == cfg.DeviceName) return;
            cfg.DeviceName = n; cfg.SaveDevice(); ShowName();
            hub.SendJson(Json.Make("t", "rename", "name", n));
        }

        void ShowName()
        {
            nameValue.Text = cfg.DeviceName; statName.Text = cfg.DeviceName; sideName.Text = cfg.DeviceName;
            Title = "AGFO Remote — " + cfg.DeviceName;
        }

        // ---------------- Bilgisayarlar ----------------
        FrameworkElement BuildComputers()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);
            compList = new StackPanel(); compList.Margin = new Thickness(-12, 0, -12, 0);
            compCount = T.Tx("", 13, T.Dim, false); compCount.VerticalAlignment = VerticalAlignment.Center;
            s.Children.Add(T.Section("", "Bilgisayarlar", T.Accent, compList, compCount));
            return Scroll(s);
        }

        void RefreshComputers()
        {
            compList.Children.Clear();
            int on = 0;
            foreach (Peer p in peers)
            {
                Peer pp = p;
                if (p.Online && !p.Me) on++;
                Grid g = new Grid();
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                Border av = T.Avatar(p.Name, 38); av.Margin = new Thickness(0, 0, 14, 0);
                if (!p.Online && !p.Me) av.Opacity = 0.45;
                g.Children.Add(av);
                StackPanel tx = new StackPanel(); tx.VerticalAlignment = VerticalAlignment.Center;
                tx.Children.Add(T.Tx(p.Name + (p.Me ? " (siz)" : ""), 15, p.Online || p.Me ? (Brush)T.Ink : T.Dim, true));
                tx.Children.Add(T.Tx(p.Host, 12.5, T.Dim, false));
                Grid.SetColumn(tx, 1); g.Children.Add(tx);
                Border badge = p.Me ? T.Badge("Bu bilgisayar", T.Dim, T.Soft)
                    : !p.Online ? T.Badge("Çevrimdışı", T.Dim, T.Soft)
                    : p.Busy ? T.Badge("Oturumda", T.Violet, T.BA(26, 0x7a3cf0))
                    : T.Badge("Çevrimiçi", T.Teal, T.BA(28, 0x00a083));
                badge.Margin = new Thickness(12, 0, 12, 0);
                if (!p.Me && Trust.Has(p.Id))
                {
                    StackPanel bs = new StackPanel(); bs.Orientation = Orientation.Horizontal; bs.VerticalAlignment = VerticalAlignment.Center;
                    Border tb2 = T.Badge("Güvenilir", T.Accent, T.BA(26, 0x1f63f0)); tb2.Margin = new Thickness(12, 0, 0, 0);
                    badge.Margin = new Thickness(6, 0, 12, 0);
                    bs.Children.Add(tb2); bs.Children.Add(badge);
                    Grid.SetColumn(bs, 2); g.Children.Add(bs);
                    badge = null;
                }
                if (badge != null) { Grid.SetColumn(badge, 2); g.Children.Add(badge); }
                if (p.Online && !p.Me)
                {
                    StackPanel acts = new StackPanel(); acts.Orientation = Orientation.Horizontal;
                    bool free = SessionFree() && !p.Busy;
                    acts.Children.Add(IconAct("", "Ekranı gör", free, delegate { Request(pp.Id, "screen"); }));
                    acts.Children.Add(IconAct("", "Dosyalara eriş", free, delegate { Request(pp.Id, "files"); }));
                    acts.Children.Add(IconAct("", "Komut satırı", free, delegate { Request(pp.Id, "shell"); }));
                    acts.Children.Add(IconAct("", "Mesaj", true, delegate { OpenChat(pp.Id, true); }));
                    acts.Children.Add(IconAct("", "Dosya gönder", true, delegate { PickAndSend(pp.Id); }));
                    if (meetOn) acts.Children.Add(IconAct("\uE714", "Görüntülü ara", true, delegate { Call(pp.Id); }));
                    Grid.SetColumn(acts, 3); g.Children.Add(acts);
                }
                Row r = new Row(g);
                if (p.Online && !p.Me)
                {
                    r.Click += delegate { ShowMachine(pp.Id); };
                    r.RightClick += delegate { ShowActions(pp.Id, r); };
                }
                else r.Cursor = Cursors.Arrow;
                compList.Children.Add(r);
            }
            compCount.Text = on + " çevrimiçi";
            if (peers.Count == 0) { TextBlock e = T.Tx("Liste bekleniyor…", 14, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4); compList.Children.Add(e); }
        }

        Pill IconAct(string glyph, string tip, bool enabled, Action click)
        {
            Pill p = new Pill(null, glyph, "ghost");
            p.Padding = new Thickness(9, 7, 9, 7); p.Margin = new Thickness(2, 0, 0, 0); p.ToolTip = tip;
            p.Enabled = enabled;
            p.Click += delegate { click(); };
            // satirin tiklamasina gitmesin
            p.MouseLeftButtonUp += delegate (object s, MouseButtonEventArgs e) { e.Handled = true; };
            return p;
        }

        void ShowActions(string id, FrameworkElement at)
        {
            if (id == null) return;
            bool free = SessionFree();
            ContextMenu cm = new ContextMenu();
            cm.Items.Add(Menu("Ekranı gör", free, delegate { Request(id, "screen"); }));
            cm.Items.Add(Menu("Dosyalara eriş", free, delegate { Request(id, "files"); }));
            cm.Items.Add(Menu("Komut satırı", free, delegate { Request(id, "shell"); }));
            cm.Items.Add(new Separator());
            cm.Items.Add(Menu("Mesaj", true, delegate { OpenChat(id, true); }));
            cm.Items.Add(Menu("Dosya gönder", true, delegate { PickAndSend(id); }));
            if (meetOn) { cm.Items.Add(new Separator()); cm.Items.Add(Menu("Görüntülü ara", true, delegate { Call(id); })); }
            cm.PlacementTarget = at; cm.Placement = System.Windows.Controls.Primitives.PlacementMode.MousePoint;
            cm.IsOpen = true;
        }

        static MenuItem Menu(string text, bool enabled, Action a)
        {
            MenuItem m = new MenuItem(); m.Header = text; m.IsEnabled = enabled; m.FontSize = 13.5; m.Padding = new Thickness(6, 5, 6, 5);
            m.Click += delegate { a(); };
            return m;
        }

        // ---------------- sol menude bagli bilgisayarlar ----------------
        void RefreshSideList()
        {
            if (sideMachines == null) return;
            sideMachines.Children.Clear();
            foreach (Peer p in peers)
            {
                if (!p.Online || p.Me) continue;
                Peer pp = p;
                bool sel = page == "machine" && machineId == p.Id;
                DockPanel d = new DockPanel();
                System.Windows.Shapes.Ellipse dot = T.Dot(p.Busy ? (Brush)T.B(0xb69cff) : T.B(0x33d6a6), 8); dot.Margin = new Thickness(0, 1, 10, 0);
                d.Children.Add(dot); DockPanel.SetDock(dot, Dock.Left);
                TextBlock t = T.Tx(p.Name, 13.5, sel ? Brushes.White : (Brush)T.SideFg, sel); t.VerticalAlignment = VerticalAlignment.Center;
                d.Children.Add(t);
                Border b = new Border(); b.Child = d; b.CornerRadius = new CornerRadius(8); b.Padding = new Thickness(40, 6, 10, 7); b.Margin = new Thickness(0, 0, 0, 2);
                b.Background = sel ? T.BA(40, 0xffffff) : Brushes.Transparent; b.Cursor = Cursors.Hand;
                b.MouseEnter += delegate { if (!(page == "machine" && machineId == pp.Id)) b.Background = T.SideHover; };
                b.MouseLeave += delegate { if (!(page == "machine" && machineId == pp.Id)) b.Background = Brushes.Transparent; };
                b.MouseLeftButtonUp += delegate { ShowMachine(pp.Id); };
                b.MouseRightButtonUp += delegate (object s, MouseButtonEventArgs e) { e.Handled = true; ShowMachine(pp.Id); ShowActions(pp.Id, b); };
                sideMachines.Children.Add(b);
            }
        }

        // ---------------- bilgisayar sayfasi ----------------
        FrameworkElement BuildMachine()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);
            Border hero = new Border(); hero.Background = T.Blue; hero.CornerRadius = new CornerRadius(14); hero.Padding = new Thickness(26, 22, 26, 22);
            hero.Effect = T.Shadow(); hero.Margin = new Thickness(0, 0, 0, 24);
            DockPanel hd = new DockPanel();
            mBadgeHost = new Border(); mBadgeHost.VerticalAlignment = VerticalAlignment.Center;
            hd.Children.Add(mBadgeHost); DockPanel.SetDock(mBadgeHost, Dock.Right);
            StackPanel ht = new StackPanel();
            mName = T.Tx("", 28, Brushes.White, true);
            mHost = T.Tx("", 14, T.BA(215, 0xffffff), false); mHost.Margin = new Thickness(0, 2, 0, 0);
            ht.Children.Add(mName); ht.Children.Add(mHost);
            hd.Children.Add(ht);
            hero.Child = hd;
            s.Children.Add(hero);

            DockPanel tr = new DockPanel();
            mTrust = new Toggle(false); mTrust.Changed += delegate (bool on) { if (machineId != null) { Trust.Set(machineId, on); UpdateUi(); TrustChanged(on); } };
            tr.Children.Add(mTrust); DockPanel.SetDock(mTrust, Dock.Right);
            StackPanel tt = new StackPanel();
            tt.Children.Add(T.Tx("Güvenilir bilgisayar", 15, T.Ink, true));
            mTrustSub = T.Tx("Bu bilgisayara izin sormadan bağlanabilir", 13, T.Dim, false);
            tt.Children.Add(mTrustSub);
            tr.Children.Add(tt);
            Border trc = T.Card(tr, new Thickness(20, 14, 20, 14)); trc.Margin = new Thickness(0, 0, 0, 24);
            s.Children.Add(trc);

            s.Children.Add(T.Caps("İzin istenir", T.Dim));
            WrapPanel w1 = new WrapPanel(); w1.Margin = new Thickness(0, 4, 0, 20);
            mScreen = new Tile("", "Ekranı gör", T.Blue); mScreen.Click += delegate { Request(machineId, "screen"); };
            mFiles = new Tile("", "Dosyalara eriş", T.Purple); mFiles.Click += delegate { Request(machineId, "files"); };
            mShell = new Tile("", "Komut satırı", T.Grad(0x343a55, 0x1f2547, 45)); mShell.Click += delegate { Request(machineId, "shell"); };
            w1.Children.Add(mScreen); w1.Children.Add(mFiles); w1.Children.Add(mShell);
            s.Children.Add(w1);
            s.Children.Add(T.Caps("İzinsiz", T.Dim));
            WrapPanel w2 = new WrapPanel(); w2.Margin = new Thickness(0, 4, 0, 0);
            mMsg = new Tile("", "Mesaj gönder", T.Hot); mMsg.Click += delegate { OpenChat(machineId, true); };
            mSend = new Tile("", "Dosya gönder", T.Green); mSend.Click += delegate { PickAndSend(machineId); };
            w2.Children.Add(mMsg); w2.Children.Add(mSend);
            mCall = new Tile("\uE714", "Görüntülü ara", T.Purple); mCall.Click += delegate { Call(machineId); };
            w2.Children.Add(mCall);
            s.Children.Add(w2);
            return Scroll(s);
        }

        void ShowMachine(string id)
        {
            machineId = id;
            UpdateMachine();
            Go("machine");
            machineId = id;
            RefreshSideList();
        }

        void UpdateMachine()
        {
            if (machineId == null || mName == null) return;
            Peer p = null;
            foreach (Peer x in peers) if (x.Id == machineId) p = x;
            mName.Text = p != null ? p.Name : NameOf(machineId);
            mHost.Text = p != null ? p.Host : "";
            string st = p == null || !p.Online ? "Çevrimdışı" : p.Busy ? "Oturumda" : "Çevrimiçi";
            mBadgeHost.Child = T.Badge(st, Brushes.White, T.BA(50, 0xffffff));
            if (mTrust != null) mTrust.Set(Trust.Has(machineId));
            bool on = p != null && p.Online, free = SessionFree() && on && !p.Busy;
            mScreen.Enabled = mFiles.Enabled = mShell.Enabled = free;
            mMsg.Enabled = mSend.Enabled = on;
            mCall.Enabled = on && meetOn; mCall.Visibility = meetOn ? Visibility.Visible : Visibility.Collapsed;
            if (page == "machine") pageTitle.Text = mName.Text;
        }

        // ---------------- Mesajlar ----------------
        FrameworkElement BuildMessages()
        {
            Grid outer = new Grid(); outer.Margin = new Thickness(28, 24, 28, 24);
            Grid g = new Grid();
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(270) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            Border left = new Border(); left.BorderBrush = T.Line; left.BorderThickness = new Thickness(0, 0, 1, 0);
            DockPanel ld = new DockPanel();
            TextBlock lh = T.Tx("Sohbetler", 15, T.Ink, true); lh.Margin = new Thickness(20, 18, 20, 10);
            ld.Children.Add(lh); DockPanel.SetDock(lh, Dock.Top);
            convList = new StackPanel(); convList.Margin = new Thickness(8, 0, 8, 8);
            ScrollViewer cs = new ScrollViewer(); cs.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; cs.Content = convList;
            ld.Children.Add(cs);
            left.Child = ld;
            g.Children.Add(left);

            Grid rightG = new Grid(); Grid.SetColumn(rightG, 1);
            DockPanel chat = new DockPanel();
            Border head = new Border(); head.BorderBrush = T.Line; head.BorderThickness = new Thickness(0, 0, 0, 1); head.Padding = new Thickness(22, 14, 22, 14);
            StackPanel hs = new StackPanel();
            chatTitle = T.Tx("", 16, T.Ink, true); chatSub = T.Tx("", 12.5, T.Dim, false);
            hs.Children.Add(chatTitle); hs.Children.Add(chatSub);
            head.Child = hs;
            chat.Children.Add(head); DockPanel.SetDock(head, Dock.Top);

            Border foot = new Border(); foot.BorderBrush = T.Line; foot.BorderThickness = new Thickness(0, 1, 0, 0); foot.Padding = new Thickness(16, 12, 16, 12);
            DockPanel fd = new DockPanel();
            chatSend = new Pill("Gönder", "", "hot"); chatSend.Margin = new Thickness(8, 0, 0, 0); chatSend.Click += delegate { SendChat(); };
            chatFile = new Pill(null, "", "outline"); chatFile.Margin = new Thickness(8, 0, 0, 0); chatFile.ToolTip = "Dosya gönder"; chatFile.Padding = new Thickness(11, 8, 11, 8);
            chatFile.Click += delegate { if (chatPeer != null) PickAndSend(chatPeer); };
            fd.Children.Add(chatSend); DockPanel.SetDock(chatSend, Dock.Right);
            fd.Children.Add(chatFile); DockPanel.SetDock(chatFile, Dock.Right);
            chatInput = new Field("Mesaj yazın");
            chatInput.Box.KeyDown += delegate (object o, KeyEventArgs e) { if (e.Key == Key.Enter) { e.Handled = true; SendChat(); } };
            fd.Children.Add(chatInput);
            foot.Child = fd;
            chat.Children.Add(foot); DockPanel.SetDock(foot, Dock.Bottom);

            chatPanel = new StackPanel(); chatPanel.Margin = new Thickness(22, 16, 22, 16);
            chatScroll = new ScrollViewer(); chatScroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; chatScroll.Content = chatPanel;
            chat.Children.Add(chatScroll);
            chatBody = chat; chat.Visibility = Visibility.Collapsed;
            rightG.Children.Add(chat);

            StackPanel empty = new StackPanel(); empty.HorizontalAlignment = HorizontalAlignment.Center; empty.VerticalAlignment = VerticalAlignment.Center;
            TextBlock ei = T.Ic("", 40, T.Off); ei.HorizontalAlignment = HorizontalAlignment.Center;
            TextBlock et = T.Tx("Bir bilgisayar seçin", 15, T.Dim, false); et.Margin = new Thickness(0, 10, 0, 0);
            empty.Children.Add(ei); empty.Children.Add(et);
            chatEmpty = empty;
            rightG.Children.Add(empty);
            g.Children.Add(rightG);

            Border card = T.Card(g, new Thickness(0));
            outer.Children.Add(card);
            return outer;
        }

        void OpenChat(string id, bool focus)
        {
            if (string.IsNullOrEmpty(id)) return;
            ShowChat(id);
            if (focus) Go("messages");
        }

        void ShowChat(string id)
        {
            chatPeer = id;
            if (page == "messages") unread.Remove(id);
            LoadHistory(id);
            chatTitle.Text = NameOf(id);
            chatEmpty.Visibility = Visibility.Collapsed; chatBody.Visibility = Visibility.Visible;
            RenderChat();
            RefreshConvs();
            UpdateUi();
        }

        void RenderChat()
        {
            chatPanel.Children.Clear();
            List<ChatItem> l;
            if (chatPeer != null && history.TryGetValue(chatPeer, out l)) foreach (ChatItem it in l) chatPanel.Children.Add(Bubble(it));
            chatScroll.ScrollToEnd();
        }

        UIElement Bubble(ChatItem it)
        {
            if (it.Note)
            {
                TextBlock n = T.Tx(it.Text + "  ·  " + it.Time, 12.5, T.Dim, false);
                n.TextWrapping = TextWrapping.Wrap; n.TextTrimming = TextTrimming.None; n.TextAlignment = TextAlignment.Center;
                n.HorizontalAlignment = HorizontalAlignment.Center; n.Margin = new Thickness(40, 6, 40, 10);
                return n;
            }
            StackPanel s = new StackPanel(); s.HorizontalAlignment = it.Me ? HorizontalAlignment.Right : HorizontalAlignment.Left; s.Margin = new Thickness(0, 0, 0, 10);
            Border b = new Border(); b.MaxWidth = 480; b.Padding = new Thickness(14, 9, 14, 10);
            b.CornerRadius = it.Me ? new CornerRadius(14, 14, 4, 14) : new CornerRadius(14, 14, 14, 4);
            b.Background = it.Me ? (Brush)T.Blue : T.Bubble;
            TextBox t = new TextBox(); t.Text = it.Text; t.IsReadOnly = true; t.BorderThickness = new Thickness(0); t.Background = Brushes.Transparent;
            t.TextWrapping = TextWrapping.Wrap; t.FontSize = 14; t.FontFamily = T.Font; t.Padding = new Thickness(0);
            t.Foreground = it.Me ? Brushes.White : (Brush)T.Ink;
            if (it.Me) t.SelectionBrush = Brushes.White;
            b.Child = t;
            s.Children.Add(b);
            TextBlock tm = T.Tx(it.Time, 11.5, T.Dim, false); tm.Margin = new Thickness(6, 3, 6, 0);
            tm.HorizontalAlignment = it.Me ? HorizontalAlignment.Right : HorizontalAlignment.Left;
            s.Children.Add(tm);
            return s;
        }

        void AddNote(string id, string text) { AddItem(id, new ChatItem { Time = Now(), Text = text, Note = true }, true); }
        static string Now() { return DateTime.Now.ToString("HH:mm"); }

        void AddItem(string id, ChatItem it, bool count)
        {
            List<ChatItem> l;
            if (!history.TryGetValue(id, out l)) { l = new List<ChatItem>(); history[id] = l; }
            l.Add(it);
            if (l.Count > 1000) l.RemoveRange(0, l.Count - 800);
            bool visible = chatPeer == id && page == "messages" && IsVisible && WindowState != WindowState.Minimized;
            if (chatPeer == id) { chatPanel.Children.Add(Bubble(it)); chatScroll.ScrollToEnd(); }
            if (count && !visible && !it.Me && !it.Note) { int n; unread.TryGetValue(id, out n); unread[id] = n + 1; }
            RefreshConvs();
        }

        void SendChat()
        {
            if (chatPeer == null) return;
            string t = chatInput.Box.Text.Trim();
            if (t.Length == 0) return;
            SendTo(chatPeer, t);
            chatInput.Box.Clear();
        }

        void SendTo(string peer, string t)
        {
            if (peer == null || t.Length == 0) return;
            if (mx != null)
            {
                string txn = mx.NewTxn();
                mxSeen.Add(txn);
                mx.Send(peer, t, txn, delegate (string err) { AddNote(peer, "Gönderilemedi: " + err); });
            }
            else hub.SendJson(Json.Make("t", "msg", "to", peer, "text", t));
            AddItem(peer, new ChatItem { Time = Now(), Who = "Siz", Text = t, Me = true }, true);
        }

        void RefreshConvs()
        {
            if (convList == null) return;
            List<Peer> items = new List<Peer>();
            foreach (Peer p in peers) if (!p.Me && (p.Online || history.ContainsKey(p.Id))) items.Add(p);
            foreach (string id in history.Keys)
            {
                bool found = false; foreach (Peer p in items) if (p.Id == id) found = true;
                if (!found) items.Add(new Peer { Id = id, Name = NameOf(id), Host = "", Online = false });
            }
            convList.Children.Clear();
            foreach (Peer p in items)
            {
                Peer pp = p;
                int n; unread.TryGetValue(p.Id, out n);
                DockPanel d = new DockPanel();
                Grid avg = new Grid(); avg.Margin = new Thickness(0, 0, 12, 0);
                Border av = T.Avatar(p.Name, 38); if (!p.Online) av.Opacity = 0.5;
                avg.Children.Add(av);
                if (p.Online)
                {
                    System.Windows.Shapes.Ellipse od = T.Dot(T.Teal, 11); od.Stroke = Brushes.White; od.StrokeThickness = 2;
                    od.HorizontalAlignment = HorizontalAlignment.Right; od.VerticalAlignment = VerticalAlignment.Bottom; od.Margin = new Thickness(0, 0, -1, -1);
                    avg.Children.Add(od);
                }
                d.Children.Add(avg); DockPanel.SetDock(avg, Dock.Left);
                if (n > 0)
                {
                    Border ub = new Border(); ub.Background = T.Hot; ub.CornerRadius = new CornerRadius(10); ub.MinWidth = 20; ub.Padding = new Thickness(6, 1, 6, 2);
                    ub.VerticalAlignment = VerticalAlignment.Center; ub.Margin = new Thickness(8, 0, 0, 0);
                    TextBlock ut = T.Tx(n.ToString(), 11.5, Brushes.White, true); ut.HorizontalAlignment = HorizontalAlignment.Center; ub.Child = ut;
                    d.Children.Add(ub); DockPanel.SetDock(ub, Dock.Right);
                }
                StackPanel tx = new StackPanel(); tx.VerticalAlignment = VerticalAlignment.Center;
                tx.Children.Add(T.Tx(p.Name, 14, p.Online ? (Brush)T.Ink : T.Dim, n > 0 || p.Id == chatPeer));
                string last = "";
                List<ChatItem> l;
                if (history.TryGetValue(p.Id, out l) && l.Count > 0) { ChatItem li = l[l.Count - 1]; last = (li.Me ? "Siz: " : "") + li.Text.Replace("\n", " "); }
                else last = p.Online ? "Çevrimiçi" : "Çevrimdışı";
                tx.Children.Add(T.Tx(last, 12.5, T.Dim, false));
                d.Children.Add(tx);
                Row r = new Row(d); r.Padding = new Thickness(10, 8, 10, 8); r.Margin = new Thickness(0, 0, 0, 2);
                r.Selected = p.Id == chatPeer;
                r.Click += delegate { if (pp.Id != chatPeer) ShowChat(pp.Id); };
                r.RightClick += delegate { if (IsOnline(pp.Id)) ShowActions(pp.Id, r); };
                convList.Children.Add(r);
            }
            if (items.Count == 0) { TextBlock e = T.Tx("Henüz sohbet yok", 13.5, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4); convList.Children.Add(e); }
            int total = 0; foreach (int x in unread.Values) total += x;
            navs["messages"].Badge = total;
            bool canSend = chatPeer != null && (IsOnline(chatPeer) || mx != null);
            chatSend.Enabled = canSend; chatFile.Enabled = canSend; chatInput.IsEnabled = chatPeer != null;
            if (chatPeer != null) chatSub.Text = IsOnline(chatPeer) ? "Çevrimiçi" : (mx != null ? "Çevrimdışı · açılınca iletilir" : "Çevrimdışı");
        }

        bool IsOnline(string id) { foreach (Peer p in peers) if (p.Id == id) return p.Online; return false; }

        // Sag alt kosede bildirim (sohbet zaten acik ve pencere ondeyse gosterilmez)
        void Notify(string peer, string from, string text, bool canReply)
        {
            bool looking = IsVisible && WindowState != WindowState.Minimized && IsActive && page == "messages" && chatPeer == peer;
            if (looking) return;
            if (toast == null)
            {
                toast = new ToastWindow();
                toast.Reply += delegate (string p, string t) { SendTo(p, t); };
                toast.OpenChat += delegate (string p) { ShowMain(); OpenChat(p, true); };
            }
            toast.ShowMessage(peer, from, text, canReply);
            if (!IsActive) { try { Native.FlashWindow(new WindowInteropHelper(this).Handle, true); } catch { } }
        }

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
            AddItem(m.Peer, new ChatItem { Time = Matrix.Time(m.Ts), Who = m.FromMe ? "Siz" : NameOf(m.Peer), Text = m.Body, Me = m.FromMe }, m.Live);
            if (m.Live && !m.FromMe)
            {
                SystemSounds.Asterisk.Play();
                if (chatPeer == null) ShowChat(m.Peer);
                Notify(m.Peer, NameOf(m.Peer), m.Body, true);
            }
        }

        void LoadHistory(string id)
        {
            if (mx == null || id == null || mxLoaded.Contains(id)) return;
            mxLoaded.Add(id);
            mx.History(id, delegate (List<MxMessage> list)
            {
                if (list.Count == 0) return;
                List<ChatItem> l = new List<ChatItem>();
                foreach (MxMessage m in list)
                {
                    if (m.EventId.Length > 0) mxSeen.Add(m.EventId);
                    if (m.TxnId.Length > 0) mxSeen.Add(m.TxnId);
                    l.Add(new ChatItem { Time = Matrix.Time(m.Ts), Who = m.FromMe ? "Siz" : NameOf(id), Text = m.Body, Me = m.FromMe });
                }
                List<ChatItem> old;
                if (history.TryGetValue(id, out old)) foreach (ChatItem it in old) if (it.Note) l.Add(it);
                history[id] = l;
                if (chatPeer == id) RenderChat();
                RefreshConvs();
            });
        }

        // ---------------- gorusme ve toplanti (Jitsi Meet) ----------------
        bool meetOn;
        string meetRoom, meetGuest, meetSelf;
        readonly HashSet<string> invited = new HashSet<string>();
        TextBlock meetState;
        Border meetLinkBox;
        TextBox meetLink;
        StackPanel meetPeople;
        Pill meetStart, meetRejoin;

        void Call(string id)
        {
            if (id == null || !meetOn) return;
            hub.SendJson(Json.Make("t", "call", "to", id));
        }

        // Gorusme penceresi: Edge varsa ayri profille uygulama penceresi olarak (kamera/mikrofon izni bir kez sorulur),
        // yoksa varsayilan tarayicida. Ahizeye basilinca sayfa "Toplanti bitti" olur; pencere burada kapatilir.
        System.Diagnostics.Process meetProc;
        DispatcherTimer meetWatch;

        static string FindEdge()
        {
            try
            {
                using (RegistryKey k = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"))
                {
                    string v = k != null ? k.GetValue("") as string : null;
                    if (!string.IsNullOrEmpty(v) && File.Exists(v.Trim('"'))) return v.Trim('"');
                }
            }
            catch { }
            foreach (Environment.SpecialFolder f in new[] { Environment.SpecialFolder.ProgramFilesX86, Environment.SpecialFolder.ProgramFiles })
            {
                try { string p = Path.Combine(Environment.GetFolderPath(f), @"Microsoft\Edge\Application\msedge.exe"); if (File.Exists(p)) return p; } catch { }
            }
            return null;
        }

        void OpenMeeting(string url)
        {
            if (string.IsNullOrEmpty(url)) return;
            bool busy = false;
            try { busy = meetProc != null && !meetProc.HasExited; } catch { }
            string edge = busy ? null : FindEdge();
            if (edge != null)
            {
                try
                {
                    string prof = Path.Combine(Config.Dir, "toplanti-profil");
                    string eargs = "--app=\"" + url + "\" --user-data-dir=\"" + prof + "\" --no-first-run --no-default-browser-check";
                    if (Elevation.IsAdmin)
                    {
                        // program yonetici modunda: tarayici normal yetkiyle acilsin
                        string q = "\"\\\"" + edge + "\\\" " + eargs.Replace("\"", "\\\"") + "\"";
                        System.Diagnostics.ProcessStartInfo rp = new System.Diagnostics.ProcessStartInfo("runas.exe", "/trustlevel:0x20000 " + q);
                        rp.UseShellExecute = false; rp.CreateNoWindow = true;
                        System.Diagnostics.Process.Start(rp);
                        meetProc = null; meetByTitle = DateTime.UtcNow;
                        WatchMeeting();
                        return;
                    }
                    System.Diagnostics.ProcessStartInfo psi = new System.Diagnostics.ProcessStartInfo(edge, eargs);
                    psi.UseShellExecute = false;
                    meetProc = System.Diagnostics.Process.Start(psi);
                    WatchMeeting();
                    return;
                }
                catch (Exception ex) { Updater.Log("toplanti penceresi acilamadi: " + ex.Message); }
            }
            try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(url) { UseShellExecute = true }); }
            catch (Exception ex) { SetStatus("Görüşme açılamadı: " + ex.Message, false); }
        }

        DateTime meetByTitle = DateTime.MinValue;
        void WatchMeeting()
        {
            if (meetWatch == null)
            {
                meetWatch = new DispatcherTimer(); meetWatch.Interval = TimeSpan.FromSeconds(1);
                meetWatch.Tick += delegate
                {
                    System.Diagnostics.Process p = meetProc;
                    if (p == null && meetByTitle != DateTime.MinValue)
                    {
                        // normal yetkiyle acilan pencere: basligindan bulunur (en cok 12 saat izlenir)
                        if ((DateTime.UtcNow - meetByTitle).TotalHours > 12) { meetWatch.Stop(); meetByTitle = DateTime.MinValue; return; }
                        try
                        {
                            foreach (System.Diagnostics.Process e in System.Diagnostics.Process.GetProcessesByName("msedge"))
                            {
                                try
                                {
                                    if ((e.MainWindowTitle ?? "").IndexOf("Toplantı bitti", StringComparison.OrdinalIgnoreCase) >= 0) e.CloseMainWindow();
                                }
                                catch { }
                                finally { e.Dispose(); }
                            }
                        }
                        catch { }
                        return;
                    }
                    try
                    {
                        if (p == null || p.HasExited) { meetWatch.Stop(); meetProc = null; return; }
                        p.Refresh();
                        if ((p.MainWindowTitle ?? "").IndexOf("Toplantı bitti", StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            try { p.CloseMainWindow(); } catch { }
                            if (!p.WaitForExit(2000)) { try { p.Kill(); } catch { } }
                            meetWatch.Stop(); meetProc = null;
                        }
                    }
                    catch { meetWatch.Stop(); meetProc = null; }
                };
            }
            meetWatch.Start();
        }

        void IncomingInvite(string id, string name, string text, string url, Action decline)
        {
            if (toast == null)
            {
                toast = new ToastWindow();
                toast.Reply += delegate (string p, string t) { SendTo(p, t); };
                toast.OpenChat += delegate (string p) { ShowMain(); OpenChat(p, true); };
            }
            toast.ShowCall(id, name, text, "Katıl", delegate { OpenMeeting(url); }, decline);
            if (!IsActive) { try { Native.FlashWindow(new WindowInteropHelper(this).Handle, true); } catch { } }
        }

        FrameworkElement BuildMeet()
        {
            StackPanel s = new StackPanel(); s.Margin = new Thickness(28, 24, 28, 24);
            Border hero = new Border(); hero.Background = T.Purple; hero.CornerRadius = new CornerRadius(14); hero.Padding = new Thickness(26, 22, 26, 22);
            hero.Effect = T.Shadow(); hero.Margin = new Thickness(0, 0, 0, 22);
            DockPanel hd = new DockPanel();
            meetStart = new Pill("Toplantı başlat", "", "hot"); meetStart.Padding = new Thickness(22, 10, 22, 11); meetStart.FontSizeText = 15;
            meetStart.VerticalAlignment = VerticalAlignment.Center;
            meetStart.Click += delegate { hub.SendJson(Json.Make("t", "meet")); };
            hd.Children.Add(meetStart); DockPanel.SetDock(meetStart, Dock.Right);
            StackPanel ht = new StackPanel();
            ht.Children.Add(T.Tx("Toplantı", 26, Brushes.White, true));
            meetState = T.Tx("Görüntülü ve sesli · ekran paylaşımı · misafir linki", 14, T.BA(215, 0xffffff), false);
            ht.Children.Add(meetState);
            hd.Children.Add(ht);
            hero.Child = hd;
            s.Children.Add(hero);

            StackPanel lk = new StackPanel();
            DockPanel lr = new DockPanel();
            Pill copy = new Pill("Kopyala", "", "blue"); copy.Margin = new Thickness(8, 0, 0, 0);
            copy.Click += delegate { try { System.Windows.Clipboard.SetText(meetLink.Text); SetStatus("Misafir linki kopyalandı", true); } catch { } };
            meetRejoin = new Pill("Toplantıya dön", "", "outline"); meetRejoin.Margin = new Thickness(8, 0, 0, 0);
            meetRejoin.Click += delegate { OpenMeeting(meetSelf); };
            lr.Children.Add(meetRejoin); DockPanel.SetDock(meetRejoin, Dock.Right);
            lr.Children.Add(copy); DockPanel.SetDock(copy, Dock.Right);
            Field lf = new Field(""); meetLink = lf.Box; meetLink.IsReadOnly = true;
            lr.Children.Add(lf);
            lk.Children.Add(T.Caps("Misafir linki", T.Dim));
            lk.Children.Add(lr);
            meetLinkBox = T.Section("", "Davet", T.Violet, lk, null);
            meetLinkBox.Margin = new Thickness(0, 0, 0, 22);
            meetLinkBox.Visibility = Visibility.Collapsed;
            s.Children.Add(meetLinkBox);

            meetPeople = new StackPanel(); meetPeople.Margin = new Thickness(-12, 0, -12, 0);
            Border pc = T.Section("", "Bilgisayarları davet et", T.Accent, meetPeople, null);
            s.Children.Add(pc);
            return Scroll(s);
        }

        void RefreshMeet()
        {
            if (meetPeople == null) return;
            bool live = meetRoom != null;
            meetLinkBox.Visibility = live ? Visibility.Visible : Visibility.Collapsed;
            if (live) meetLink.Text = meetGuest;
            meetStart.Text = live ? "Yeni toplantı" : "Toplantı başlat";
            meetState.Text = live ? "Toplantı açık · linki paylaşın ya da bilgisayarları davet edin" : "Görüntülü ve sesli · ekran paylaşımı · misafir linki";
            meetPeople.Children.Clear();
            foreach (Peer p in peers)
            {
                if (p.Me || !p.Online) continue;
                Peer pp = p;
                DockPanel d = new DockPanel();
                Border av = T.Avatar(p.Name, 34); av.Margin = new Thickness(0, 0, 12, 0);
                d.Children.Add(av); DockPanel.SetDock(av, Dock.Left);
                bool done = invited.Contains(p.Id);
                Pill inv = new Pill(done ? "Davet edildi" : "Davet et", done ? "" : "", done ? "outline" : "blue");
                inv.Enabled = live && !done; inv.VerticalAlignment = VerticalAlignment.Center;
                inv.Click += delegate { hub.SendJson(Json.Make("t", "meetinvite", "room", meetRoom, "to", new List<object> { pp.Id })); invited.Add(pp.Id); RefreshMeet(); };
                d.Children.Add(inv); DockPanel.SetDock(inv, Dock.Right);
                StackPanel tx = new StackPanel(); tx.VerticalAlignment = VerticalAlignment.Center;
                tx.Children.Add(T.Tx(p.Name, 14.5, T.Ink, true));
                tx.Children.Add(T.Tx(p.Host, 12.5, T.Dim, false));
                d.Children.Add(tx);
                Row r = new Row(d); r.Cursor = Cursors.Arrow;
                meetPeople.Children.Add(r);
            }
            if (meetPeople.Children.Count == 0) { TextBlock e = T.Tx("Çevrimiçi bilgisayar yok", 14, T.Dim, false); e.Margin = new Thickness(12, 4, 12, 4); meetPeople.Children.Add(e); }
            else if (!live) { TextBlock e = T.Tx("Önce toplantıyı başlatın", 13, T.Dim, false); e.Margin = new Thickness(12, 6, 12, 0); meetPeople.Children.Add(e); }
        }

        // ---------------- yasam dongusu ----------------
        protected override void OnClosing(System.ComponentModel.CancelEventArgs e)
        {
            if (!exiting)
            {
                e.Cancel = true;
                if (fullscreen) ToggleFullscreen();
                Hide();
                tray.ShowBalloonTip(3000, "AGFO Remote", "Arka planda çalışmaya devam ediyor.", System.Windows.Forms.ToolTipIcon.Info);
                return;
            }
            base.OnClosing(e);
        }

        void ElevatedExit() { Dispatcher.BeginInvoke(new Action(ExitApp)); }
        void TrustChanged(bool on) { if (on) Elevation.EnsureForTrust(!IsVisible, true, ElevatedExit); }

        public void ExitApp()
        {
            exiting = true;
            try { if (host != null) host.Stop(); } catch { }
            try { hub.Stop(); } catch { }
            try { if (mx != null) mx.Stop(); } catch { }
            try { tray.Visible = false; tray.Dispose(); } catch { }
            try { if (toast != null) toast.Destroy(); } catch { }
            try { Close(); } catch { }
            Application.Current.Shutdown();
        }

        void ShowMain()
        {
            Show();
            if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal;
            Activate();
            try { Native.SetForegroundWindow(new WindowInteropHelper(this).Handle); } catch { }
        }

        void SetStatus(string s, bool ok)
        {
            statusText.Text = s;
            statusDot.Fill = ok ? T.Teal : T.Orange;
            sideDot.Fill = ok ? T.B(0x33d6a6) : T.Orange;
            sideState.Text = !connected ? "Bağlantı yok" : (host != null || viewer != null) ? "Oturum açık" : "Bağlı";
            if (statConn != null)
            {
                statConn.Text = !connected ? "Yok" : (host != null || viewer != null) ? "Oturumda" : "Hazır";
                statConnSub.Text = !connected ? "yeniden deneniyor" : "güvenli bağlantı";
            }
        }

        void Info(string s, bool bad)
        {
            connectInfo.Text = s; connectInfo.Foreground = bad ? T.Orange : T.Dim;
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
                    meetOn = Json.Bool(m, "meet");
                    navs["meet"].Visibility = meetOn ? Visibility.Visible : Visibility.Collapsed;
                    SetTasksUrl(Json.Str(m, "tasks"));
                    UpdateUi();
                    Updater.Log("baglandi, surum " + Program.Version + " (yeni arayuz), sunucudaki " + latest);
                    TryUpdate();
                    break;
                case "peers": FillPeers(m); break;
                case "call":
                    {
                        Dictionary<string, object> fr = Json.Obj(m, "from");
                        string cid = Json.Str(fr, "id"), cname = Json.Str(fr, "name"), url = Json.Str(m, "url"), room = Json.Str(m, "room");
                        names[cid] = cname;
                        IncomingInvite(cid, cname, "Görüntülü arıyor", url, delegate { hub.SendJson(Json.Make("t", "callreply", "to", cid, "room", room, "ok", false)); });
                        break;
                    }
                case "callurl":
                    OpenMeeting(Json.Str(m, "url"));
                    SetStatus(Json.Str(Json.Obj(m, "to"), "name") + " aranıyor…", true);
                    break;
                case "callreply":
                    if (!Json.Bool(m, "ok")) { SetStatus(Json.Str(Json.Obj(m, "from"), "name") + " görüşmeyi kabul etmedi", false); Notify(Json.Str(Json.Obj(m, "from"), "id"), Json.Str(Json.Obj(m, "from"), "name"), "Görüşmeyi kabul etmedi", false); }
                    break;
                case "meeturl":
                    meetRoom = Json.Str(m, "room"); meetGuest = Json.Str(m, "guest"); meetSelf = Json.Str(m, "url");
                    invited.Clear();
                    RefreshMeet();
                    OpenMeeting(meetSelf);
                    break;
                case "meetinvite":
                    {
                        Dictionary<string, object> fr = Json.Obj(m, "from");
                        string cid = Json.Str(fr, "id"), cname = Json.Str(fr, "name");
                        names[cid] = cname;
                        IncomingInvite(cid, cname, "Sizi toplantıya çağırıyor", Json.Str(m, "url"), null);
                        break;
                    }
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
                        Info("", false);
                        OpenSession(Json.Str(m, "kind"), Json.Str(m, "sid"), Json.Str(Json.Obj(m, "peer"), "name"));
                        SetStatus("Oturum açık", true);
                        break;
                    }
                case "incoming":
                    {
                        Dictionary<string, object> fr = Json.Obj(m, "from");
                        string fid = Json.Str(fr, "id"), fname = Json.Str(fr, "name"), kind = Json.Str(m, "kind");
                        bool verified = Json.Bool(fr, "verified");
                        // guvenilir bilgisayar: izin sormadan kabul (kimligini sunucuda kanitlamis olmali)
                        if (verified && Trust.Has(fid))
                        {
                            hub.SendJson(Json.Make("t", "answer", "sid", Json.Str(m, "sid"), "accept", true));
                            Updater.Log("guvenilir baglanti kabul: " + fname + " (" + kind + ")");
                            break;
                        }
                        Incoming(Json.Str(m, "sid"), fname, kind);
                        pendingFrom = verified ? fid : null;
                        acceptAlways.Visibility = verified ? Visibility.Visible : Visibility.Collapsed;
                        break;
                    }
                case "start":
                    {
                        EndHost();
                        Dictionary<string, object> peerO = Json.Obj(m, "peer");
                        string pn = Json.Str(peerO, "name"), kind = Json.Str(m, "kind");
                        bool peerTrusted = Json.Bool(peerO, "verified") && Trust.Has(Json.Str(peerO, "id"));
                        if (kind == "files") host = new FileHost(hub, pn);
                        else if (kind == "shell") host = new ShellHost(hub, pn);
                        else host = new HostSession(hub, Json.Str(m, "sid"), pn, peerTrusted);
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
                case "opr": if (viewerForm != null) ScreenOpr(m); else if (viewer != null) viewer.OnReply(m); break;
                case "info": if (viewerForm != null) ScreenInfo(m); break;
                case "msg":
                    {
                        Dictionary<string, object> from = Json.Obj(m, "from");
                        string id = Json.Str(from, "id"), nm = Json.Str(from, "name");
                        if (id.Length == 0) break;
                        names[id] = nm;
                        AddItem(id, new ChatItem { Time = Now(), Who = nm, Text = Json.Str(m, "text") }, true);
                        if (chatPeer == null) ShowChat(id);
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
                        if (host != null) { EndHost(); tray.ShowBalloonTip(3000, "AGFO Remote", "Oturum bitti.", System.Windows.Forms.ToolTipIcon.Info); }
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
            FrameworkElement pg;
            NavItem ns = navs["session"];
            if (kind == "files") { FilesPage f = new FilesPage(hub, peer, end); pg = f; viewer = f; ns.Set("", "Dosyalar · " + peer); }
            else if (kind == "shell") { ShellPage s = new ShellPage(hub, peer, end); pg = s; viewer = s; ns.Set("", "Komut satırı · " + peer); }
            else
            {
                viewerForm = new ViewerForm(hub, sid, peer, end, ToggleFullscreen);
                viewerForm.HideBar();
                System.Windows.Forms.Integration.WindowsFormsHost wfh = new System.Windows.Forms.Integration.WindowsFormsHost();
                wfh.Child = viewerForm;
                screenPeer = peer;
                pg = ScreenPage(peer, wfh, end); viewer = viewerForm;
                StartClip();
                ns.Set("", "Ekran · " + peer);
            }
            ((Grid)pages["session"]).Children.Add(pg);
            viewerPage = pg;
            ns.Visibility = Visibility.Visible;
            ShowMain();
            Go("session");
            UpdateUi();
        }

        Pill fullBtn;

        // Uzak ekran sayfasi: koyu ust cubuk (ad, hiz, Kontrol, Tam ekran, Bitir) + ekran
        FrameworkElement ScreenPage(string peer, System.Windows.Forms.Integration.WindowsFormsHost wfh, Action end)
        {
            DockPanel d = new DockPanel(); d.Background = T.B(0x0f1536);
            Border bar = new Border(); bar.Background = T.Side; bar.Padding = new Thickness(16, 8, 12, 8);
            DockPanel bd = new DockPanel();
            StackPanel r = new StackPanel(); r.Orientation = Orientation.Horizontal;

            // goruntu ayari: Hiz / Dengeli / Kalite
            Border seg = new Border(); seg.CornerRadius = new CornerRadius(8); seg.Background = T.BA(30, 0xffffff); seg.Padding = new Thickness(3); seg.Margin = new Thickness(0, 0, 12, 0);
            StackPanel sg = new StackPanel(); sg.Orientation = Orientation.Horizontal; seg.Child = sg;
            string[] qn = { "Hız", "Dengeli", "Kalite" };
            Pill[] qp = new Pill[3];
            int cur = ViewerForm.SavedMode();
            Action paint = delegate { for (int i = 0; i < 3; i++) qp[i].SetKind(i == cur ? "hot" : "side"); };
            for (int i = 0; i < 3; i++)
            {
                int k = i;
                qp[i] = new Pill(qn[i], null, "side"); qp[i].Padding = new Thickness(10, 4, 10, 5); qp[i].CornerRadius = new CornerRadius(6);
                qp[i].Click += delegate { cur = k; paint(); if (viewerForm != null) viewerForm.SetMode(k); };
                sg.Children.Add(qp[i]);
            }
            paint();
            viewerForm.SetMode(cur);
            r.Children.Add(seg);

            // yan panel dugmeleri: Dosyalar, PowerShell
            filesBtn = BarIcon("", "Dosyalar"); filesBtn.Click += delegate { TogglePanel("files"); };
            shellBtn = BarIcon("", "PowerShell"); shellBtn.Click += delegate { TogglePanel("shell"); };
            Pill panoBtn = BarIcon("\uE722", "Panoya ekle");
            panoBtn.Click += delegate { SnapshotToPano(); };
            Pill adminBtn = BarIcon("\uE7EF", "Yönetici PowerShell");
            adminBtn.Click += delegate { hub.SendJson(Json.Make("t", "in", "e", "adminps", "x", 0, "y", 0, "b", 0, "d", 0, "vk", 0)); SetStatus("Yönetici PowerShell açılıyor…", true); };
            Pill cadBtn = BarIcon("\uE72E", "Ctrl+Alt+Del");
            cadBtn.Click += delegate { hub.SendJson(Json.Make("t", "in", "e", "cad", "x", 0, "y", 0, "b", 0, "d", 0, "vk", 0)); SetStatus("Ctrl+Alt+Del gönderiliyor…", true); };
            r.Children.Add(filesBtn); r.Children.Add(shellBtn); r.Children.Add(adminBtn); r.Children.Add(cadBtn); r.Children.Add(panoBtn);

            // pano ve kontrol anahtarlari
            Toggle clipT = new Toggle(clipOn); clipT.VerticalAlignment = VerticalAlignment.Center; clipT.Margin = new Thickness(12, 0, 0, 0);
            clipT.Changed += delegate (bool on) { clipOn = on; if (vclip != null) vclip.Enabled = on; SendClipMode(); SaveClipPref(); };
            TextBlock pl = T.Tx("Pano", 13.5, T.SideFg, false); pl.VerticalAlignment = VerticalAlignment.Center; pl.Margin = new Thickness(7, 0, 12, 0);
            Toggle ctl = new Toggle(true); ctl.VerticalAlignment = VerticalAlignment.Center;
            ctl.Changed += delegate (bool on) { if (viewerForm != null) viewerForm.ControlOn = on; };
            TextBlock cl = T.Tx("Kontrol", 13.5, T.SideFg, false); cl.VerticalAlignment = VerticalAlignment.Center; cl.Margin = new Thickness(7, 0, 12, 0);
            r.Children.Add(clipT); r.Children.Add(pl); r.Children.Add(ctl); r.Children.Add(cl);

            fullBtn = BarIcon("", "Tam ekran"); fullBtn.Click += delegate { ToggleFullscreen(); };
            Pill endBtn = new Pill("Bitir", "", "hot"); endBtn.Margin = new Thickness(8, 0, 0, 0);
            endBtn.Click += delegate { end(); };
            r.Children.Add(fullBtn); r.Children.Add(endBtn);
            bd.Children.Add(r); DockPanel.SetDock(r, Dock.Right);

            StackPanel l = new StackPanel(); l.Orientation = Orientation.Horizontal;
            System.Windows.Shapes.Ellipse dot = T.Dot(T.B(0x33d6a6), 8); dot.Margin = new Thickness(0, 1, 10, 0);
            TextBlock st = T.Tx("", 12.5, T.SideDim, false); st.VerticalAlignment = VerticalAlignment.Center;
            l.Children.Add(dot); l.Children.Add(st);
            bd.Children.Add(l);
            bar.Child = bd;
            viewerForm.StatsChanged += delegate (string t) { st.Text = (vlan != null ? "Yerel ağ · " : "Sunucu üzerinden · ") + t; };
            d.Children.Add(bar); DockPanel.SetDock(bar, Dock.Top);

            // ekran + sagda acilir panel
            screenGrid = new Grid();
            screenGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            screenGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(0) });
            screenGrid.Children.Add(wfh);
            sidePanel = new Grid(); sidePanel.Background = T.Content;
            Grid.SetColumn(sidePanel, 1);
            screenGrid.Children.Add(sidePanel);
            d.Children.Add(screenGrid);
            return d;
        }

        Pill filesBtn, shellBtn;
        Grid screenGrid, sidePanel;
        FilesPage sideFiles;
        ShellPage sideShell;
        string panelKind;
        string screenPeer;
        ClipSync vclip;
        Transfers clipTx;
        bool clipOn = LoadClipPref();
        uint clipSentSeq;

        Pill BarIcon(string glyph, string tip)
        {
            Pill p = new Pill(null, glyph, "side");
            p.Padding = new Thickness(10, 7, 10, 7); p.Margin = new Thickness(2, 0, 0, 0); p.ToolTip = tip;
            return p;
        }

        static bool LoadClipPref()
        {
            try { return File.ReadAllText(Path.Combine(Config.Dir, "pano.txt")).Trim() != "0"; } catch { return true; }
        }
        void SaveClipPref() { try { File.WriteAllText(Path.Combine(Config.Dir, "pano.txt"), clipOn ? "1" : "0"); } catch { } }

        void SendClipMode() { hub.SendJson(Json.Make("t", "in", "e", "clipmode", "x", 0, "y", 0, "b", 0, "d", clipOn ? 1 : 0, "vk", 0)); }

        // Ekran oturumunda yan panel: Dosyalar ya da PowerShell (ayni dugme kapatir)
        void TogglePanel(string kind)
        {
            if (screenGrid == null) return;
            if (panelKind == kind) kind = null;
            panelKind = kind;
            sidePanel.Children.Clear();
            if (kind == "files")
            {
                if (sideFiles == null) sideFiles = new FilesPage(hub, screenPeer, delegate { TogglePanel(null); }, true);
                sidePanel.Children.Add(sideFiles);
            }
            else if (kind == "shell")
            {
                if (sideShell == null) sideShell = new ShellPage(hub, screenPeer, delegate { TogglePanel(null); }, true);
                sidePanel.Children.Add(sideShell);
                Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate { if (sideShell != null) sideShell.FocusInput(); }));
            }
            screenGrid.ColumnDefinitions[1].Width = kind == null ? new GridLength(0) : new GridLength(Math.Min(560, Math.Max(420, ActualWidth * 0.4)));
            filesBtn.SetKind(kind == "files" ? "hot" : "side");
            shellBtn.SetKind(kind == "shell" ? "hot" : "side");
            if (kind == null) FocusSession();
        }

        // Ekran oturumunda karsidan gelen dosya/komut/pano iletilerini dagit
        void ScreenOpr(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o"), fid = Json.Str(m, "fid");
            if (fid.Length > 0)
            {
                bool clipMsg = o == "start" ? Json.Str(m, "clip").Length > 0 : (clipTx != null && (vclip != null && vclip.Owns(fid) || clipOutgoing.Contains(fid)));
                if (clipMsg && clipTx != null) { clipTx.Handle(m); return; }
                if (sideFiles != null) sideFiles.OnReply(m);
                return;
            }
            if (o == "out" || o == "cwd" || o == "done" || (o == "err" && !m.ContainsKey("msg"))) { if (sideShell != null) sideShell.OnReply(m); return; }
            if (sideFiles != null) sideFiles.OnReply(m);
        }

        readonly HashSet<string> clipOutgoing = new HashSet<string>();

        void StartClip()
        {
            vclip = new ClipSync(delegate (string t) { if (clipOn) hub.SendJson(Json.Make("t", "in", "e", "clip", "x", 0, "y", 0, "b", 0, "d", 0, "vk", 0, "s", t)); }, null);
            vclip.Enabled = clipOn;
            vclip.Note += delegate (string n) { SetStatus(n, true); };
            clipTx = new Transfers(delegate (Dictionary<string, object> m) { m["t"] = "op"; return hub.SendJson(m); },
                delegate (Dictionary<string, object> m) { return vclip != null ? vclip.Target(m) : null; });
            DateTime last = DateTime.MinValue;
            clipTx.Progress += delegate (string fid, string name, bool inc, long done, long total)
            {
                if ((DateTime.Now - last).TotalMilliseconds < 400 && done < total) return;
                last = DateTime.Now;
                SetStatus("Pano: " + name + "  " + Transfers.Size(done) + " / " + Transfers.Size(total), true);
            };
            clipTx.Finished += delegate (string fid, string name, bool inc, string path, string err)
            {
                clipOutgoing.Remove(fid);
                if (inc && vclip != null) vclip.Arrived(fid, err);
                else if (err != null) SetStatus("Pano: " + name + ": " + err, false);
                else if (clipOutgoing.Count == 0) SetStatus("Pano: dosyalar gönderildi", true);
            };
            viewerForm.PasteFiles = PasteFilesToRemote;
            SendClipMode();
        }

        // Ekranda Ctrl+V: panoda dosya varsa ve karsiya henuz gitmediyse once gonder, karsi taraf gelince yapistirir
        bool PasteFilesToRemote()
        {
            if (!clipOn || clipTx == null) return false;
            string[] items = ClipSync.LocalFiles();
            if (items == null) return false;
            uint seq = ClipSync.Seq();
            if (seq == clipSentSeq) return false;
            long total; string[] tops;
            List<KeyValuePair<string, string>> list = ClipSync.Expand(items, out total, out tops);
            if (total > ClipSync.MaxFiles) { SetStatus("Panodaki dosyalar 200 MB'tan büyük; Dosyalar panelini kullanın", false); return true; }
            if (list.Count == 0) return false;
            clipSentSeq = seq;
            string batch = Guid.NewGuid().ToString("N");
            hub.SendJson(Json.Make("t", "in", "e", "clipbegin", "x", 0, "y", 0, "b", 0, "d", 0, "vk", 0,
                "batch", batch, "count", list.Count, "names", new List<object>(tops), "paste", true));
            foreach (KeyValuePair<string, string> it in list)
            {
                try { clipOutgoing.Add(clipTx.SendFile(it.Key, null, Json.Make("clip", batch, "rel", it.Value))); }
                catch (Exception ex) { SetStatus(Path.GetFileName(it.Key) + ": " + ex.Message, false); }
            }
            SetStatus("Pano: " + list.Count + " dosya gönderiliyor (" + Transfers.Size(total) + ")", true);
            return true;
        }

        LanLink vlan;

        // Ekran sahibi ayni agdaysa dogrudan baglan (olmazsa sunucu yolu surer)
        void TryLan(Dictionary<string, object> m)
        {
            ViewerForm vf = viewerForm;
            if (vf == null || vlan != null) return;
            List<string> ips = new List<string>();
            foreach (object o in Ui.Arr(m, "ips")) ips.Add(Convert.ToString(o));
            byte[] key;
            try { key = Convert.FromBase64String(Json.Str(m, "key")); } catch { return; }
            int port = Json.Int(m, "port");
            if (ips.Count == 0 || port <= 0 || key.Length != 32) return;
            LanLink.Connect(ips, port, key, delegate (LanLink l)
            {
                l.Received += delegate (byte type, byte[] data)
                {
                    if (type == LanLink.TFrame) Dispatcher.BeginInvoke(new Action(delegate { if (viewerForm == vf && viewer != null) viewer.OnFrame(data); }));
                };
                l.Closed += delegate
                {
                    Dispatcher.BeginInvoke(new Action(delegate
                    {
                        if (vlan != l) return;
                        vlan = null; vf.Lan = null;
                        if (viewerForm == vf) SetStatus("Yerel ağ bağlantısı koptu · sunucu üzerinden devam", true);
                    }));
                };
                Dispatcher.BeginInvoke(new Action(delegate
                {
                    if (viewerForm != vf) { l.Close(); return; }
                    vlan = l; vf.Lan = l;
                    Updater.Log("yerel ag baglantisi: " + l.Remote);
                    SetStatus("Yerel ağ üzerinden bağlı (" + l.Remote + ")", true);
                }));
            });
        }

        void ScreenInfo(Dictionary<string, object> m)
        {
            string e = Json.Str(m, "e");
            if (e == "lan") { TryLan(m); return; }
            if (vclip == null) return;
            if (e == "clip") vclip.SetText(Json.Str(m, "s"));
            else if (e == "clipnote") { string cn = Json.Str(m, "s"); SetStatus(cn, cn.EndsWith("açıldı") || cn.EndsWith("gönderildi")); }
            else if (e == "clipbegin" && clipOn)
            {
                List<string> nm = new List<string>();
                foreach (object o in Ui.Arr(m, "names")) nm.Add(Convert.ToString(o));
                vclip.Begin(Json.Str(m, "batch"), Json.Int(m, "count"), nm.ToArray(), false);
            }
        }

        void StopScreenTools()
        {
            LanLink vl = vlan; vlan = null;
            if (vl != null) { try { vl.Close(); } catch { } }
            try { if (clipTx != null) clipTx.CancelAll(); } catch { }
            try { if (sideFiles != null) sideFiles.CloseByServer(null); } catch { }
            if (vclip != null) { vclip.Dispose(); vclip = null; }
            clipTx = null; sideFiles = null; sideShell = null; panelKind = null; screenGrid = null; sidePanel = null;
            clipOutgoing.Clear(); clipSentSeq = 0;
        }

        void EndViewer(string reason)
        {
            if (viewer == null) return;
            if (fullscreen) ToggleFullscreen();
            ISessionView v = viewer; FrameworkElement pg = viewerPage;
            viewer = null; viewerPage = null; viewerForm = null;
            StopScreenTools();
            bool wasCurrent = page == "session";
            try { ((Grid)pages["session"]).Children.Remove(pg); } catch { }
            try { v.CloseByServer(reason); } catch { }
            try { if (pg is IDisposable) ((IDisposable)pg).Dispose(); } catch { }
            try { DockPanel dp = pg as DockPanel; if (dp != null) foreach (UIElement c in dp.Children) if (c is IDisposable) ((IDisposable)c).Dispose(); } catch { }
            navs["session"].Visibility = Visibility.Collapsed;
            if (wasCurrent) Go("home");
            if (!string.IsNullOrEmpty(reason)) Info("Oturum bitti: " + reason, false);
        }

        void EndHost() { if (host != null) { host.Stop(); host = null; } }

        void ToggleFullscreen()
        {
            fullscreen = !fullscreen;
            Visibility v = fullscreen ? Visibility.Collapsed : Visibility.Visible;
            side.Visibility = topBar.Visibility = statusBar.Visibility = topLine.Visibility = v;
            Grid.SetColumn(pageHost.Parent as UIElement, fullscreen ? 0 : 1);
            Grid.SetColumnSpan(pageHost.Parent as UIElement, fullscreen ? 2 : 1);
            if (fullscreen)
            {
                fsState = WindowState; fsBounds = new Rect(Left, Top, Width, Height);
                WindowState = WindowState.Normal;
                root.Margin = new Thickness(0);
                ResizeMode = ResizeMode.NoResize;
                Left = 0; Top = 0; Width = SystemParameters.PrimaryScreenWidth; Height = SystemParameters.PrimaryScreenHeight;
                Topmost = true;
            }
            else
            {
                Topmost = false; ResizeMode = ResizeMode.CanResize;
                Left = fsBounds.Left; Top = fsBounds.Top; Width = fsBounds.Width; Height = fsBounds.Height;
                WindowState = fsState;
                root.Margin = WindowState == WindowState.Maximized ? new Thickness(7) : new Thickness(0);
            }
            if (viewerForm != null) { viewerForm.SetFullscreenText(fullscreen); if (fullBtn != null) { fullBtn.Text = fullscreen ? "Küçült" : "Tam ekran"; fullBtn.Glyph = fullscreen ? "\uE73F" : "\uE740"; } FocusSession(); }
        }

        // ---------------- izin seridi ----------------
        void Incoming(string sid, string from, string kind)
        {
            HideAccept();
            pendingSid = sid;
            acceptText.Text = kind == "files" ? from + " dosyalarınıza erişmek istiyor" : kind == "shell" ? from + " komut satırınızı kullanmak istiyor" : from + " ekranınıza bağlanmak istiyor";
            acceptLeft = 40; acceptNo.Text = "Reddet (40)";
            acceptBar.Visibility = Visibility.Visible;
            SystemSounds.Asterisk.Play();
            ShowMain();
            Topmost = true; Topmost = false;
            acceptTimer = new DispatcherTimer(); acceptTimer.Interval = TimeSpan.FromSeconds(1);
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
            if (acceptTimer != null) { acceptTimer.Stop(); acceptTimer = null; }
            acceptBar.Visibility = Visibility.Collapsed;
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
            int on = 0; foreach (Peer p in peers) if (p.Online && !p.Me) on++;
            statOnline.Text = on.ToString();
            RefreshConvs();
            RefreshSideList();
            UpdateUi();
        }

        void UpdateUi()
        {
            if (connectBtn == null) return;
            bool free = SessionFree();
            if (waitingSid != null) { connectBtn.Text = "Vazgeç"; connectBtn.Glyph = ""; connectBtn.SetKind("violet"); connectBtn.Enabled = true; }
            else
            {
                connectBtn.Text = "Bağlan"; connectBtn.Glyph = ""; connectBtn.SetKind("hot");
                connectBtn.Enabled = free && targetId != null && connected;
            }
            if (targetList != null) RefreshTargets();
            quickMsg.Enabled = quickFile.Enabled = targetId != null;
            if (waitingSid == null) connectBtn.Enabled = free && targetId != null && connected;
            RefreshComputers();
            RefreshMeet();
            if (machineId != null) UpdateMachine();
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
                AddNote(id, line);
                if (inc && err == null) { SystemSounds.Asterisk.Play(); Notify(id, NameOf(id), "Dosya gönderdi: " + name + "\n" + Path.GetDirectoryName(path), false); }
            };
            pushes[id] = t;
            return t;
        }

        void PickAndSend(string id)
        {
            if (id == null) return;
            OpenFileDialog d = new OpenFileDialog();
            d.Multiselect = true; d.Title = NameOf(id) + " · dosya gönder";
            if (d.ShowDialog(this) != true) return;
            Transfers t = PushTx(id);
            foreach (string f in d.FileNames)
            {
                try { t.SendFile(f, null, null); }
                catch (Exception ex) { SetStatus(Path.GetFileName(f) + ": " + ex.Message, false); }
            }
        }

        // ---------------- otomatik guncelleme ----------------
        string latest = "";
        DispatcherTimer updTimer;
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
                    updTimer = new DispatcherTimer(); updTimer.Interval = TimeSpan.FromSeconds(60);
                    updTimer.Tick += delegate { TryUpdate(); };
                    updTimer.Start();
                }
                return;
            }
            if (updTimer != null) { updTimer.Stop(); updTimer = null; }
            versionText.Text = "Sürüm " + Program.Version + " · " + latest + " yükleniyor";
            bool hidden = !IsVisible;
            Updater.Start(cfg, latest, hidden,
                delegate (string msg) { Dispatcher.BeginInvoke(new Action(delegate { SetStatus(msg, true); })); },
                delegate () { Dispatcher.BeginInvoke(new Action(delegate { ExitApp(); })); },
                delegate (string err) { Dispatcher.BeginInvoke(new Action(delegate { SetStatus(err, false); })); });
        }

        static bool IsAutostart()
        {
            if (Elevation.Configured) return Elevation.TaskEnabled();
            try { using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey)) return k != null && k.GetValue(RunName) != null; } catch { return false; }
        }
        static void SetAutostart(bool on)
        {
            if (Elevation.Configured) { Elevation.SetTaskEnabled(on); return; }
            try
            {
                using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey, true))
                {
                    if (k == null) return;
                    if (on) k.SetValue(RunName, "\"" + System.Windows.Forms.Application.ExecutablePath + "\" /gizli");
                    else k.DeleteValue(RunName, false);
                }
            }
            catch { }
        }
    }

    // Yan menu ogesi: ikon, yazi, sayac; secili olan turuncu-pembe
    internal class NavItem : Border
    {
        public event Action Click;
        readonly TextBlock icon, label, count;
        readonly Border countBox;
        bool active;

        public NavItem(string glyph, string text)
        {
            CornerRadius = new CornerRadius(8); Padding = new Thickness(14, 9, 12, 10); Margin = new Thickness(0, 0, 0, 4); Cursor = Cursors.Hand;
            DockPanel d = new DockPanel();
            icon = T.Ic(glyph, 15, T.SideFg); icon.Margin = new Thickness(0, 1, 12, 0);
            d.Children.Add(icon); DockPanel.SetDock(icon, Dock.Left);
            countBox = new Border(); countBox.CornerRadius = new CornerRadius(9); countBox.Padding = new Thickness(7, 0, 7, 1); countBox.Background = T.Hot;
            countBox.Visibility = Visibility.Collapsed; countBox.VerticalAlignment = VerticalAlignment.Center;
            count = T.Tx("", 11.5, Brushes.White, true); countBox.Child = count;
            d.Children.Add(countBox); DockPanel.SetDock(countBox, Dock.Right);
            label = T.Tx(text, 14, T.SideFg, false); label.VerticalAlignment = VerticalAlignment.Center;
            d.Children.Add(label);
            Child = d;
            Paint(false);
            MouseEnter += delegate { Paint(true); };
            MouseLeave += delegate { Paint(false); };
            MouseLeftButtonUp += delegate { if (Click != null) Click(); };
        }

        public string Label { get { return label.Text; } }
        public void Set(string glyph, string text) { icon.Text = glyph; label.Text = text; }

        public int Badge
        {
            set { count.Text = value.ToString(); countBox.Visibility = value > 0 ? Visibility.Visible : Visibility.Collapsed; countBox.Background = active ? (Brush)T.BA(70, 0xffffff) : T.Hot; }
        }

        public bool Active { get { return active; } set { active = value; Paint(IsMouseOver); } }

        void Paint(bool over)
        {
            Background = active ? (Brush)T.Hot : over ? T.SideHover : Brushes.Transparent;
            Effect = active ? T.Glow(0xff3d7f) : null;
            label.Foreground = icon.Foreground = active ? Brushes.White : (Brush)T.SideFg;
            label.FontWeight = active ? FontWeights.SemiBold : FontWeights.Normal;
            countBox.Background = active ? (Brush)T.BA(70, 0xffffff) : T.Hot;
        }
    }

    // Bilgisayar sayfasindaki buyuk islem kutucugu
    internal class Tile : Border
    {
        public event Action Click;
        bool enabled = true;

        public Tile(string glyph, string text, Brush accent)
        {
            Width = 176; Height = 128; Margin = new Thickness(0, 0, 16, 16);
            Background = Brushes.White; CornerRadius = new CornerRadius(12); Padding = new Thickness(18, 18, 18, 16);
            Effect = T.Shadow(); Cursor = Cursors.Hand;
            StackPanel s = new StackPanel();
            Border ic = new Border(); ic.Width = 46; ic.Height = 46; ic.CornerRadius = new CornerRadius(12); ic.Background = accent; ic.HorizontalAlignment = HorizontalAlignment.Left;
            TextBlock g = T.Ic(glyph, 20, Brushes.White); g.HorizontalAlignment = HorizontalAlignment.Center; ic.Child = g;
            s.Children.Add(ic);
            TextBlock t = T.Tx(text, 15, T.Ink, true); t.Margin = new Thickness(0, 16, 0, 0);
            s.Children.Add(t);
            Child = s;
            MouseEnter += delegate { if (enabled) Background = T.Soft; };
            MouseLeave += delegate { Background = Brushes.White; };
            MouseLeftButtonUp += delegate { if (enabled && Click != null) Click(); };
        }

        public bool Enabled
        {
            get { return enabled; }
            set { enabled = value; Opacity = value ? 1 : 0.45; Cursor = value ? Cursors.Hand : Cursors.Arrow; }
        }
    }
}
