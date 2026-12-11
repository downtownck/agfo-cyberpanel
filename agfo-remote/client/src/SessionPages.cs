// AGFO Remote istemcisi - yeni arayuzde oturum sayfalari: uzak dosyalar ve uzak komut satiri (izinli oturum)
using System;
using System.Collections.Generic;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Media;

namespace AgfoRemote
{
    // Sayfa ust bandi: ikon, baslik, sagda dugmeler
    internal static class PageBar
    {
        public static Border Make(string glyph, string title, params UIElement[] right)
        {
            Border b = new Border(); b.Background = Brushes.White; b.BorderBrush = T.Line; b.BorderThickness = new Thickness(0, 0, 0, 1);
            b.Padding = new Thickness(24, 12, 20, 12);
            DockPanel d = new DockPanel();
            StackPanel r = new StackPanel(); r.Orientation = Orientation.Horizontal;
            foreach (UIElement e in right) { FrameworkElement fe = e as FrameworkElement; if (fe != null) fe.Margin = new Thickness(8, 0, 0, 0); r.Children.Add(e); }
            d.Children.Add(r); DockPanel.SetDock(r, Dock.Right);
            Border ic = new Border(); ic.Width = 32; ic.Height = 32; ic.CornerRadius = new CornerRadius(8); ic.Background = T.Blue; ic.Margin = new Thickness(0, 0, 12, 0);
            TextBlock g = T.Ic(glyph, 15, Brushes.White); g.HorizontalAlignment = HorizontalAlignment.Center; ic.Child = g;
            d.Children.Add(ic); DockPanel.SetDock(ic, Dock.Left);
            TextBlock t = T.Tx(title, 16, T.Ink, true); t.VerticalAlignment = VerticalAlignment.Center;
            d.Children.Add(t);
            b.Child = d;
            return b;
        }
    }

    // ---------------- Uzak dosyalar ----------------
    internal class FilesPage : UserControl, ISessionView
    {
        public class Item
        {
            public string Name { get; set; }
            public string Size { get; set; }
            public string Mod { get; set; }
            public string Icon { get; set; }
            public Brush Color { get; set; }
            public Dictionary<string, object> Data;
        }

        readonly Hub hub;
        readonly Field pathBox, folderName;
        readonly FrameworkElement folderRow;
        readonly ListView list;
        readonly TextBlock status;
        readonly Transfers tx;
        readonly Dictionary<string, string> saveAs = new Dictionary<string, string>();
        string current = "";

        public FilesPage(Hub h, string peer, Action onEnd) : this(h, peer, onEnd, false) { }

        // panel: ekran oturumunun yan paneli (Bitir yerine kapatma dugmesi, dar kenar bosluklari)
        public FilesPage(Hub h, string peer, Action onEnd, bool panel)
        {
            hub = h;
            Background = T.Content; FontFamily = T.Font;
            DockPanel root = new DockPanel();
            Pill end = panel ? new Pill(null, "", "outline") : new Pill("Bitir", "", "hot");
            if (panel) { end.Padding = new Thickness(10, 7, 10, 7); end.ToolTip = "Paneli kapat"; }
            end.Click += delegate { onEnd(); };
            Border bar = PageBar.Make("", panel ? "Dosyalar" : peer + " · Dosyalar", end);
            root.Children.Add(bar); DockPanel.SetDock(bar, Dock.Top);

            Grid main = new Grid(); main.Margin = panel ? new Thickness(12) : new Thickness(24, 18, 24, 18);
            DockPanel card = new DockPanel();

            // yol cubugu
            DockPanel nav = new DockPanel(); nav.Margin = new Thickness(16, 14, 16, 10);
            Pill up = new Pill(null, "", "outline"); up.ToolTip = "Yukarı"; up.Padding = new Thickness(11, 8, 11, 8); up.Click += delegate { Up(); };
            Pill go = new Pill("Git", null, "blue"); go.Margin = new Thickness(8, 0, 0, 0); go.Click += delegate { Open(pathBox.Box.Text.Trim()); };
            nav.Children.Add(up); DockPanel.SetDock(up, Dock.Left);
            nav.Children.Add(go); DockPanel.SetDock(go, Dock.Right);
            pathBox = new Field("Klasör yolu"); pathBox.Margin = new Thickness(8, 0, 0, 0);
            pathBox.Box.KeyDown += delegate (object s, KeyEventArgs e) { if (e.Key == Key.Enter) { e.Handled = true; Open(pathBox.Box.Text.Trim()); } };
            nav.Children.Add(pathBox);
            card.Children.Add(nav); DockPanel.SetDock(nav, Dock.Top);

            // yeni klasor satiri
            DockPanel fr = new DockPanel(); fr.Margin = new Thickness(16, 0, 16, 10); fr.Visibility = Visibility.Collapsed;
            Pill mkNo = new Pill("Vazgeç", null, "outline"); mkNo.Margin = new Thickness(8, 0, 0, 0); mkNo.Click += delegate { folderRow.Visibility = Visibility.Collapsed; };
            Pill mkOk = new Pill("Oluştur", null, "blue"); mkOk.Margin = new Thickness(8, 0, 0, 0); mkOk.Click += delegate { NewFolder(); };
            fr.Children.Add(mkNo); DockPanel.SetDock(mkNo, Dock.Right);
            fr.Children.Add(mkOk); DockPanel.SetDock(mkOk, Dock.Right);
            folderName = new Field("Yeni klasör adı");
            folderName.Box.KeyDown += delegate (object s, KeyEventArgs e) { if (e.Key == Key.Enter) { e.Handled = true; NewFolder(); } else if (e.Key == Key.Escape) folderRow.Visibility = Visibility.Collapsed; };
            fr.Children.Add(folderName);
            folderRow = fr;
            card.Children.Add(fr); DockPanel.SetDock(fr, Dock.Top);

            // alt cubuk
            Border foot = new Border(); foot.BorderBrush = T.Line; foot.BorderThickness = new Thickness(0, 1, 0, 0); foot.Padding = new Thickness(16, 10, 16, 10);
            DockPanel fd = new DockPanel();
            StackPanel btns = new StackPanel(); btns.Orientation = Orientation.Horizontal;
            Pill re = new Pill("Yenile", "", "outline"); re.Click += delegate { Open(current); };
            Pill mk = new Pill("Yeni klasör", "", "outline"); mk.Margin = new Thickness(8, 0, 0, 0);
            mk.Click += delegate { if (current.Length == 0) { Status("Önce bir klasör açın", true); return; } folderName.Box.Text = ""; folderRow.Visibility = Visibility.Visible; folderName.Box.Focus(); };
            Pill put = new Pill("Yükle", "", "outline"); put.Margin = new Thickness(8, 0, 0, 0); put.Click += delegate { Upload(); };
            Pill get = new Pill("İndir", "", "blue"); get.Margin = new Thickness(8, 0, 0, 0); get.Click += delegate { Download(); };
            btns.Children.Add(re); btns.Children.Add(mk); btns.Children.Add(put); btns.Children.Add(get);
            fd.Children.Add(btns); DockPanel.SetDock(btns, Dock.Right);
            status = T.Tx("", 13, T.Dim, false); status.VerticalAlignment = VerticalAlignment.Center;
            fd.Children.Add(status);
            foot.Child = fd;
            card.Children.Add(foot); DockPanel.SetDock(foot, Dock.Bottom);

            // liste
            list = new ListView(); list.BorderThickness = new Thickness(0); list.Margin = new Thickness(8, 0, 8, 0); list.FontSize = 14;
            list.SelectionMode = SelectionMode.Single;
            GridView gv = new GridView();
            GridViewColumn cName = new GridViewColumn(); cName.Header = "Ad"; cName.Width = panel ? 250 : 420;
            FrameworkElementFactory sp = new FrameworkElementFactory(typeof(StackPanel)); sp.SetValue(StackPanel.OrientationProperty, Orientation.Horizontal);
            FrameworkElementFactory ic = new FrameworkElementFactory(typeof(TextBlock));
            ic.SetBinding(TextBlock.TextProperty, new Binding("Icon")); ic.SetBinding(TextBlock.ForegroundProperty, new Binding("Color"));
            ic.SetValue(TextBlock.FontFamilyProperty, T.Icons); ic.SetValue(TextBlock.FontSizeProperty, 15.0);
            ic.SetValue(TextBlock.MarginProperty, new Thickness(0, 2, 10, 0)); ic.SetValue(TextBlock.VerticalAlignmentProperty, VerticalAlignment.Center);
            FrameworkElementFactory nm = new FrameworkElementFactory(typeof(TextBlock));
            nm.SetBinding(TextBlock.TextProperty, new Binding("Name")); nm.SetValue(TextBlock.VerticalAlignmentProperty, VerticalAlignment.Center);
            sp.AppendChild(ic); sp.AppendChild(nm);
            DataTemplate dt = new DataTemplate(); dt.VisualTree = sp; cName.CellTemplate = dt;
            gv.Columns.Add(cName);
            GridViewColumn cSize = new GridViewColumn(); cSize.Header = "Boyut"; cSize.Width = panel ? 80 : 110; cSize.DisplayMemberBinding = new Binding("Size"); gv.Columns.Add(cSize);
            GridViewColumn cMod = new GridViewColumn(); cMod.Header = "Değişiklik"; cMod.Width = panel ? 130 : 170; cMod.DisplayMemberBinding = new Binding("Mod"); gv.Columns.Add(cMod);
            list.View = gv;
            Style rs = new Style(typeof(ListViewItem));
            rs.Setters.Add(new Setter(Control.PaddingProperty, new Thickness(4, 6, 4, 6)));
            list.ItemContainerStyle = rs;
            list.MouseDoubleClick += delegate { OpenSelected(); };
            list.KeyDown += delegate (object s, KeyEventArgs e) { if (e.Key == Key.Enter) { e.Handled = true; OpenSelected(); } else if (e.Key == Key.Back) { e.Handled = true; Up(); } };
            card.Children.Add(list);

            main.Children.Add(T.Card(card, new Thickness(0)));
            root.Children.Add(main);
            Content = root;

            tx = new Transfers(delegate (Dictionary<string, object> m) { m["t"] = "op"; return hub.SendJson(m); },
                delegate (Dictionary<string, object> m) { string p; return saveAs.TryGetValue(Json.Str(m, "fid"), out p) ? p : null; });
            tx.Progress += delegate (string fid, string name, bool inc, long done, long total)
            {
                Status((inc ? "İndiriliyor: " : "Yükleniyor: ") + name + "  " + Transfers.Size(done) + " / " + Transfers.Size(total), false);
            };
            tx.Finished += delegate (string fid, string name, bool inc, string path, string err)
            {
                saveAs.Remove(fid);
                if (err != null) { Status(name + ": " + err, true); return; }
                Status(inc ? "İndirildi: " + path : "Yüklendi: " + name, false);
                if (!inc) Open(current);
            };
            Open("");
        }

        void Status(string t, bool bad) { status.Text = t; status.Foreground = bad ? T.Orange : T.Dim; }

        void Open(string p) { Status("Açılıyor…", false); hub.SendJson(Json.Make("t", "op", "o", "ls", "path", p)); }

        void Up()
        {
            if (current.Length == 0) return;
            string t = current.TrimEnd('\\', '/'), parent = null;
            if (t.Length > 0 && !t.EndsWith(":")) { try { parent = Path.GetDirectoryName(t); } catch { } }
            Open(parent ?? "");
        }

        Item Selected() { return list.SelectedItem as Item; }

        void OpenSelected()
        {
            Item it = Selected();
            if (it == null) return;
            if (Json.Bool(it.Data, "d")) Open(Json.Str(it.Data, "p")); else Download();
        }

        void Download()
        {
            Item it = Selected();
            if (it == null) { Status("Bir dosya seçin", true); return; }
            if (Json.Bool(it.Data, "d")) { Status("Klasör indirilemez; bir dosya seçin", true); return; }
            Microsoft.Win32.SaveFileDialog d = new Microsoft.Win32.SaveFileDialog();
            d.FileName = Json.Str(it.Data, "n");
            d.InitialDirectory = Transfers.DownloadDir();
            try { Directory.CreateDirectory(d.InitialDirectory); } catch { }
            if (d.ShowDialog(Window.GetWindow(this)) != true) return;
            string fid = Guid.NewGuid().ToString("N");
            saveAs[fid] = d.FileName;
            if (File.Exists(d.FileName)) { try { File.Delete(d.FileName); } catch { } }
            hub.SendJson(Json.Make("t", "op", "o", "get", "path", Json.Str(it.Data, "p"), "fid", fid));
            Status("İndirme başlıyor…", false);
        }

        void Upload()
        {
            if (current.Length == 0) { Status("Önce bir klasör açın", true); return; }
            Microsoft.Win32.OpenFileDialog d = new Microsoft.Win32.OpenFileDialog();
            d.Multiselect = true;
            if (d.ShowDialog(Window.GetWindow(this)) != true) return;
            foreach (string f in d.FileNames)
            {
                try { tx.SendFile(f, null, Json.Make("dir", current)); }
                catch (Exception ex) { Status(Path.GetFileName(f) + ": " + ex.Message, true); }
            }
        }

        void NewFolder()
        {
            string n = folderName.Box.Text.Trim();
            if (n.Length == 0) return;
            folderRow.Visibility = Visibility.Collapsed;
            hub.SendJson(Json.Make("t", "op", "o", "mkdir", "path", Path.Combine(current, Transfers.SafeName(n))));
        }

        public void OnReply(Dictionary<string, object> m)
        {
            if (tx.Handle(m)) return;
            string o = Json.Str(m, "o");
            if (o == "err") { Status(Json.Str(m, "msg"), true); return; }
            if (o != "ls") return;
            current = Json.Str(m, "path"); pathBox.Box.Text = current;
            List<Item> items = new List<Item>();
            foreach (object x in Ui.Arr(m, "items"))
            {
                Dictionary<string, object> it = x as Dictionary<string, object>; if (it == null) continue;
                bool dir = Json.Bool(it, "d");
                long size = 0; long.TryParse(Json.Str(it, "s"), out size);
                string p = Json.Str(it, "p");
                bool drive = dir && p.Length <= 3 && p.Contains(":");
                items.Add(new Item
                {
                    Name = Json.Str(it, "n"), Size = dir ? "" : Transfers.Size(size), Mod = Json.Str(it, "m"),
                    Icon = drive ? "" : dir ? "" : "", Color = dir ? (Brush)T.Amber : T.Dim, Data = it
                });
            }
            list.ItemsSource = items;
            Status(items.Count + " öğe", false);
        }

        public void OnFrame(byte[] data) { }

        public void CloseByServer(string reason) { tx.CancelAll(); }
    }

    // ---------------- Uzak komut satiri ----------------
    internal class ShellPage : UserControl, ISessionView
    {
        readonly Hub hub;
        readonly TextBox log, input;
        readonly TextBlock prompt;
        readonly Pill stop;
        readonly List<string> history = new List<string>();
        int hpos;

        public ShellPage(Hub h, string peer, Action onEnd) : this(h, peer, onEnd, false) { }

        public ShellPage(Hub h, string peer, Action onEnd, bool panel)
        {
            hub = h;
            Background = T.Content; FontFamily = T.Font;
            DockPanel root = new DockPanel();
            stop = new Pill("Durdur", "", "outline"); stop.Enabled = false;
            stop.Click += delegate { hub.SendJson(Json.Make("t", "op", "o", "kill")); };
            Pill end = panel ? new Pill(null, "", "outline") : new Pill("Bitir", "", "hot");
            if (panel) { end.Padding = new Thickness(10, 7, 10, 7); end.ToolTip = "Paneli kapat"; }
            end.Click += delegate { onEnd(); };
            Border bar = PageBar.Make("", panel ? "PowerShell" : peer + " · Komut satırı", stop, end);
            root.Children.Add(bar); DockPanel.SetDock(bar, Dock.Top);

            Grid main = new Grid(); main.Margin = panel ? new Thickness(12) : new Thickness(24, 18, 24, 18);
            Border term = new Border(); term.CornerRadius = new CornerRadius(12); term.Background = T.B(0x161b3d); term.Effect = T.Shadow();
            DockPanel td = new DockPanel();

            // pencere basligi gibi ust serit
            Border th = new Border(); th.Padding = new Thickness(14, 10, 14, 10); th.BorderBrush = T.BA(30, 0xffffff); th.BorderThickness = new Thickness(0, 0, 0, 1);
            StackPanel dots = new StackPanel(); dots.Orientation = Orientation.Horizontal;
            dots.Children.Add(Dot(0xff5f57)); dots.Children.Add(Dot(0xffbd2e)); dots.Children.Add(Dot(0x28c840));
            TextBlock tt = T.Tx("PowerShell", 12.5, T.SideDim, false); tt.Margin = new Thickness(10, 0, 0, 0); tt.VerticalAlignment = VerticalAlignment.Center;
            dots.Children.Add(tt);
            th.Child = dots;
            td.Children.Add(th); DockPanel.SetDock(th, Dock.Top);

            Border inRow = new Border(); inRow.Padding = new Thickness(16, 10, 16, 12); inRow.BorderBrush = T.BA(30, 0xffffff); inRow.BorderThickness = new Thickness(0, 1, 0, 0);
            DockPanel id = new DockPanel();
            prompt = T.Tx("PS> ", 13.5, T.B(0x7cc4ff), true); prompt.FontFamily = T.Mono; prompt.VerticalAlignment = VerticalAlignment.Top; prompt.Margin = new Thickness(0, 3, 0, 0);
            prompt.TextTrimming = TextTrimming.CharacterEllipsis; prompt.MaxWidth = 420;
            id.Children.Add(prompt); DockPanel.SetDock(prompt, Dock.Left);
            input = new TextBox(); input.Background = Brushes.Transparent; input.BorderThickness = new Thickness(0); input.Foreground = Brushes.White;
            input.CaretBrush = Brushes.White; input.FontFamily = T.Mono; input.FontSize = 13.5; input.Padding = new Thickness(4, 2, 4, 2);
            // cok satirli betik yapistirilabilir: Enter gonderir, Shift+Enter yeni satir
            input.AcceptsReturn = true; input.AcceptsTab = true; input.TextWrapping = TextWrapping.NoWrap;
            input.MaxHeight = 160; input.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; input.HorizontalScrollBarVisibility = ScrollBarVisibility.Auto;
            input.PreviewKeyDown += OnKey;
            id.Children.Add(input);
            inRow.Child = id;
            td.Children.Add(inRow); DockPanel.SetDock(inRow, Dock.Bottom);

            log = new TextBox(); log.IsReadOnly = true; log.Background = Brushes.Transparent; log.BorderThickness = new Thickness(0);
            log.Foreground = T.B(0xdfe3ff); log.FontFamily = T.Mono; log.FontSize = 13; log.Padding = new Thickness(14, 10, 14, 10);
            log.TextWrapping = TextWrapping.NoWrap; log.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; log.HorizontalScrollBarVisibility = ScrollBarVisibility.Auto;
            log.SelectionBrush = T.B(0x7cc4ff);
            td.Children.Add(log);
            term.Child = td;
            main.Children.Add(term);
            root.Children.Add(main);
            Content = root;
            Append("PowerShell · klasör (cd) korunur · uzun komutu Durdur keser");
        }

        static System.Windows.Shapes.Ellipse Dot(uint c) { System.Windows.Shapes.Ellipse e = T.Dot(T.B(c), 11); e.Margin = new Thickness(0, 0, 6, 0); return e; }

        public void FocusInput() { input.Focus(); Keyboard.Focus(input); }

        void OnKey(object s, KeyEventArgs e)
        {
            if (e.Key == Key.Enter && (Keyboard.Modifiers & ModifierKeys.Shift) != 0) return; // yeni satir
            if (e.Key == Key.Enter)
            {
                e.Handled = true;
                string c = input.Text.Replace("\r\n", "\n").TrimEnd();
                if (c.Trim().Length == 0) return;
                if (c.Trim() == "cls" || c.Trim() == "clear") { log.Clear(); input.Clear(); return; }
                Append(prompt.Text + c.Replace("\n", "\r\n>> "));
                hub.SendJson(Json.Make("t", "op", "o", "in", "s", c));
                history.Add(c); hpos = history.Count; input.Clear();
                stop.Enabled = true;
            }
            else if (e.Key == Key.Up && history.Count > 0 && input.LineCount <= 1) { e.Handled = true; hpos = Math.Max(0, hpos - 1); input.Text = history[hpos]; input.CaretIndex = input.Text.Length; }
            else if (e.Key == Key.Down && history.Count > 0 && input.LineCount <= 1) { e.Handled = true; hpos = Math.Min(history.Count, hpos + 1); input.Text = hpos < history.Count ? history[hpos] : ""; input.CaretIndex = input.Text.Length; }
        }

        void Append(string line)
        {
            if (log.Text.Length > 400000) log.Text = log.Text.Substring(log.Text.Length - 200000);
            log.AppendText((log.Text.Length > 0 ? "\r\n" : "") + line);
            log.ScrollToEnd();
        }

        public void OnReply(Dictionary<string, object> m)
        {
            string o = Json.Str(m, "o"), t = Json.Str(m, "s");
            if (o == "out") Append(t);
            else if (o == "err") Append("! " + t);
            else if (o == "cwd") prompt.Text = "PS " + t + "> ";
            else if (o == "done") stop.Enabled = false;
        }

        public void OnFrame(byte[] data) { }

        public void CloseByServer(string reason) { }
    }
}
