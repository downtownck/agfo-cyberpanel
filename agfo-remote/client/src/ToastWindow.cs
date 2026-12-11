// AGFO Remote istemcisi - sag alt kosede mesaj bildirimi (yeni arayuz): gonderen, mesaj, yanit kutusu, Gonder, Ac.
// Odak calmaz; uzerine gelince ya da yazarken kapanmaz; ~15 sn sonra kendiliginden kapanir.
using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;

namespace AgfoRemote
{
    internal class ToastWindow : Window
    {
        readonly TextBlock title, body;
        readonly Field reply;
        readonly Pill send, open;
        readonly Border avatarHost;
        readonly DispatcherTimer timer;
        int left;
        string peer;
        bool destroying;

        public event Action<string, string> Reply;   // karsi kimlik, metin
        public event Action<string> OpenChat;         // karsi kimlik

        public ToastWindow()
        {
            WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent;
            ShowInTaskbar = false; Topmost = true; ShowActivated = false; ResizeMode = ResizeMode.NoResize;
            Width = 384; SizeToContent = SizeToContent.Height; FontFamily = T.Font;
            UseLayoutRounding = true;

            Border card = new Border(); card.Margin = new Thickness(12); card.CornerRadius = new CornerRadius(14); card.Background = Brushes.White;
            System.Windows.Media.Effects.DropShadowEffect sh = T.Shadow(); sh.Opacity = 0.22; sh.BlurRadius = 22; card.Effect = sh;
            DockPanel d = new DockPanel();

            Border head = new Border(); head.Background = T.Side; head.CornerRadius = new CornerRadius(14, 14, 0, 0); head.Padding = new Thickness(14, 10, 8, 10);
            DockPanel hd = new DockPanel();
            Pill close = new Pill(null, "", "side"); close.Padding = new Thickness(8, 5, 8, 5);
            ((TextBlock)((StackPanel)close.Child).Children[0]).FontSize = 10;
            close.Click += delegate { Hide(); };
            hd.Children.Add(close); DockPanel.SetDock(close, Dock.Right);
            avatarHost = new Border(); avatarHost.Margin = new Thickness(0, 0, 10, 0);
            hd.Children.Add(avatarHost); DockPanel.SetDock(avatarHost, Dock.Left);
            StackPanel ht = new StackPanel(); ht.VerticalAlignment = VerticalAlignment.Center;
            title = T.Tx("", 14.5, Brushes.White, true);
            ht.Children.Add(title);
            ht.Children.Add(T.Tx("AGFO Remote", 11.5, T.SideDim, false));
            hd.Children.Add(ht);
            head.Child = hd;
            d.Children.Add(head); DockPanel.SetDock(head, Dock.Top);

            Border foot = new Border(); foot.Background = T.Soft; foot.CornerRadius = new CornerRadius(0, 0, 14, 14); foot.Padding = new Thickness(12, 10, 12, 12);
            DockPanel fd = new DockPanel();
            open = new Pill("Aç", null, "outline"); open.Margin = new Thickness(6, 0, 0, 0); open.Padding = new Thickness(12, 7, 12, 8);
            open.Click += delegate
            {
                if (callMode) { Action dc = onDecline; onDecline = null; Hide(); if (dc != null) dc(); return; }
                if (OpenChat != null && peer != null) OpenChat(peer); Hide();
            };
            send = new Pill("Gönder", null, "hot"); send.Margin = new Thickness(6, 0, 0, 0); send.Padding = new Thickness(12, 7, 12, 8);
            send.Click += delegate
            {
                if (callMode) { Action j = onJoin; onDecline = null; Hide(); if (j != null) j(); return; }
                DoReply();
            };
            fd.Children.Add(open); DockPanel.SetDock(open, Dock.Right);
            fd.Children.Add(send); DockPanel.SetDock(send, Dock.Right);
            reply = new Field("Yanıt yazın");
            reply.Box.KeyDown += delegate (object s, KeyEventArgs e)
            {
                if (e.Key == Key.Enter) { e.Handled = true; DoReply(); }
                else if (e.Key == Key.Escape) { e.Handled = true; Hide(); }
            };
            fd.Children.Add(reply);
            foot.Child = fd;
            d.Children.Add(foot); DockPanel.SetDock(foot, Dock.Bottom);

            body = T.Tx("", 14, T.Ink, false);
            body.TextWrapping = TextWrapping.Wrap; body.TextTrimming = TextTrimming.CharacterEllipsis; body.MaxHeight = 96;
            body.Margin = new Thickness(16, 12, 16, 12); body.Cursor = Cursors.Hand;
            body.MouseLeftButtonUp += delegate { if (callMode) return; if (OpenChat != null && peer != null) OpenChat(peer); Hide(); };
            d.Children.Add(body);

            card.Child = d;
            Content = card;

            timer = new DispatcherTimer(); timer.Interval = TimeSpan.FromSeconds(1);
            timer.Tick += delegate
            {
                if (IsMouseOver || reply.Box.Text.Length > 0) return;
                if (callMode && --left <= 0) { Action dc = onDecline; onDecline = null; Hide(); if (dc != null) dc(); return; }
                if (--left <= 0) Hide();
            };
            SizeChanged += delegate { Place(); };
            IsVisibleChanged += delegate { if (!IsVisible) { timer.Stop(); body.Text = ""; } };
            SourceInitialized += delegate
            {
                // Alt+Tab listesinde gorunmesin
                try
                {
                    IntPtr h = new WindowInteropHelper(this).Handle;
                    int ex = Native.GetWindowLong(h, -20);
                    Native.SetWindowLong(h, -20, ex | 0x80);
                }
                catch { }
            };
        }

        void Place()
        {
            Rect wa = SystemParameters.WorkArea;
            Left = wa.Right - ActualWidth;
            Top = wa.Bottom - ActualHeight;
        }

        void DoReply()
        {
            string t = reply.Box.Text.Trim();
            if (t.Length == 0 || peer == null) return;
            if (Reply != null) Reply(peer, t);
            reply.Box.Clear();
            body.Text = "Siz: " + t;
            left = 4;
        }

        // canReply: yanit kutusu gorunsun mu (dosya bildirimlerinde hayir)
        public void ShowMessage(string peerId, string from, string text, bool canReply)
        {
            if (callMode && IsVisible) return; // arama kutusu acikken mesaj onu ortmesin
            NormalMode();
            bool samePeer = IsVisible && peer == peerId;
            peer = peerId;
            title.Text = from;
            avatarHost.Child = T.Avatar(from, 32);
            body.Text = samePeer && body.Text.Length > 0 && body.Text.Length < 400 ? body.Text + "\n" + text : text;
            reply.Visibility = send.Visibility = canReply ? Visibility.Visible : Visibility.Collapsed;
            left = 15;
            if (!IsVisible) Show();
            Place();
            Topmost = false; Topmost = true;
            timer.Start();
        }

        bool callMode;
        Action onJoin, onDecline;

        // Gelen arama / toplanti daveti: Katil ve Reddet (40 sn icinde cevap yoksa reddedilmis sayilir)
        public void ShowCall(string peerId, string from, string text, string joinText, Action join, Action decline)
        {
            if (IsVisible && callMode && onDecline != null) { Action d = onDecline; onDecline = null; d(); }
            callMode = true; onJoin = join; onDecline = decline;
            peer = peerId;
            title.Text = from;
            avatarHost.Child = T.Avatar(from, 32);
            body.Text = text;
            reply.Visibility = Visibility.Collapsed;
            send.Visibility = Visibility.Visible; send.Text = joinText;
            open.Text = "Reddet";
            left = 40;
            if (!IsVisible) Show();
            Place();
            Topmost = false; Topmost = true;
            timer.Start();
            try { System.Media.SystemSounds.Exclamation.Play(); } catch { }
        }

        void NormalMode()
        {
            if (!callMode) return;
            callMode = false; onJoin = null; onDecline = null;
            send.Text = "Gönder"; open.Text = "Aç";
        }

        public void Destroy() { destroying = true; Close(); }

        protected override void OnClosing(System.ComponentModel.CancelEventArgs e)
        {
            if (!destroying) { e.Cancel = true; Hide(); return; }
            base.OnClosing(e);
        }
    }
}
