// AGFO Remote istemcisi - yeni arayuz (WPF) icin renkler ve yapi taslari: dugme, metin kutusu, anahtar, kart.
// Renkler AGFO Domain Center ile ayni: lacivert-mor yan menu, turuncu-pembe vurgu, mavi kartlar.
using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Effects;

namespace AgfoRemote
{
    internal static class T
    {
        public static Color C(uint rgb) { return Color.FromRgb((byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb); }
        public static SolidColorBrush B(uint rgb) { SolidColorBrush b = new SolidColorBrush(C(rgb)); b.Freeze(); return b; }
        public static SolidColorBrush BA(byte a, uint rgb) { Color c = C(rgb); c.A = a; SolidColorBrush b = new SolidColorBrush(c); b.Freeze(); return b; }

        public static LinearGradientBrush Grad(uint a, uint b, double angle)
        {
            double r = angle * Math.PI / 180;
            LinearGradientBrush g = new LinearGradientBrush(C(a), C(b), new Point(0.5 - Math.Cos(r) / 2, 0.5 - Math.Sin(r) / 2), new Point(0.5 + Math.Cos(r) / 2, 0.5 + Math.Sin(r) / 2));
            g.Freeze();
            return g;
        }

        public static readonly SolidColorBrush Ink = B(0x1f2547);
        public static readonly SolidColorBrush Text = B(0x343a55);
        public static readonly SolidColorBrush Dim = B(0x6e7496);
        public static readonly SolidColorBrush Accent = B(0x1f63f0);
        public static readonly SolidColorBrush Violet = B(0x7a3cf0);
        public static readonly SolidColorBrush Teal = B(0x00a083);
        public static readonly SolidColorBrush Amber = B(0xe89400);
        public static readonly SolidColorBrush Coral = B(0xf2385a);
        public static readonly SolidColorBrush Orange = B(0xff5f3d);
        public static readonly SolidColorBrush Content = B(0xf2f4fb);
        public static readonly SolidColorBrush Line = B(0xe3e7f1);
        public static readonly SolidColorBrush Soft = B(0xf5f7fc);
        public static readonly SolidColorBrush Bubble = B(0xeef1f8);
        public static readonly SolidColorBrush SideFg = B(0xd9ddff);
        public static readonly SolidColorBrush SideDim = BA(150, 0xd9ddff);
        public static readonly SolidColorBrush SideHover = BA(22, 0xffffff);
        public static readonly SolidColorBrush Off = B(0xc9cfdf);

        public static readonly LinearGradientBrush Hot = Grad(0xff5f3d, 0xff3d7f, 0);
        public static readonly LinearGradientBrush Blue = Grad(0x1f63f0, 0x5a45f0, 45);
        public static readonly LinearGradientBrush Purple = Grad(0x5a45f0, 0x9a3cf0, 45);
        public static readonly LinearGradientBrush Green = Grad(0x00a083, 0x0b93c9, 45);
        public static readonly LinearGradientBrush Side = Grad(0x17205c, 0x3d1773, 90);
        public static readonly LinearGradientBrush TopLine = Grad(0x1f63f0, 0xff3d7f, 0);
        public static readonly FontFamily Font = new FontFamily("Segoe UI");
        public static readonly FontFamily Icons = new FontFamily("Segoe MDL2 Assets, Segoe UI Symbol");
        public static readonly FontFamily Mono = new FontFamily("Consolas");

        public static DropShadowEffect Shadow()
        {
            DropShadowEffect e = new DropShadowEffect();
            e.Color = C(0x17205c); e.Opacity = 0.10; e.BlurRadius = 18; e.ShadowDepth = 4; e.Direction = 270;
            return e;
        }

        public static DropShadowEffect Glow(uint rgb)
        {
            DropShadowEffect e = new DropShadowEffect();
            e.Color = C(rgb); e.Opacity = 0.35; e.BlurRadius = 14; e.ShadowDepth = 4; e.Direction = 270;
            return e;
        }

        public static TextBlock Tx(string s, double size, Brush fg, bool bold)
        {
            TextBlock t = new TextBlock();
            t.Text = s; t.FontSize = size; t.Foreground = fg; t.FontFamily = Font;
            if (bold) t.FontWeight = FontWeights.SemiBold;
            t.TextTrimming = TextTrimming.CharacterEllipsis;
            return t;
        }

        public static TextBlock Ic(string glyph, double size, Brush fg)
        {
            TextBlock t = new TextBlock();
            t.Text = glyph; t.FontFamily = Icons; t.FontSize = size; t.Foreground = fg;
            t.VerticalAlignment = VerticalAlignment.Center;
            return t;
        }

        // Kucuk buyuk harf baslik (BU BILGISAYAR gibi)
        public static TextBlock Caps(string s, Brush fg)
        {
            TextBlock t = Tx(s.ToUpper(new System.Globalization.CultureInfo("tr-TR")), 11, fg, true);
            t.Margin = new Thickness(0, 0, 0, 6);
            return t;
        }

        // Beyaz kart
        public static Border Card(UIElement child, Thickness pad)
        {
            Border b = new Border();
            b.Background = Brushes.White; b.CornerRadius = new CornerRadius(12); b.Padding = pad;
            b.Effect = Shadow(); b.Child = child;
            return b;
        }

        // Domain Center bolum karti: solda renkli serit, ikon, baslik; altinda icerik
        public static Border Section(string glyph, string title, Brush stripe, UIElement body, UIElement right)
        {
            DockPanel d = new DockPanel();
            Border head = new Border();
            head.BorderBrush = Line; head.BorderThickness = new Thickness(0, 0, 0, 1); head.Padding = new Thickness(0, 0, 0, 12);
            head.Margin = new Thickness(0, 0, 0, 14);
            DockPanel hp = new DockPanel();
            Border s = new Border(); s.Width = 4; s.Height = 22; s.CornerRadius = new CornerRadius(2); s.Background = stripe; s.Margin = new Thickness(0, 0, 12, 0);
            hp.Children.Add(s); DockPanel.SetDock(s, Dock.Left);
            if (glyph != null) { TextBlock ic = Ic(glyph, 15, stripe); ic.Margin = new Thickness(0, 0, 8, 0); hp.Children.Add(ic); DockPanel.SetDock(ic, Dock.Left); }
            if (right != null) { hp.Children.Add(right); DockPanel.SetDock(right, Dock.Right); }
            TextBlock tt = Tx(title, 16, Ink, true); tt.VerticalAlignment = VerticalAlignment.Center;
            hp.Children.Add(tt);
            head.Child = hp;
            d.Children.Add(head); DockPanel.SetDock(head, Dock.Top);
            d.Children.Add(body);
            return Card(d, new Thickness(20, 16, 20, 18));
        }

        // Renkli istatistik karti (Domain Center ust kartlari gibi)
        public static Border Stat(string label, TextBlock value, TextBlock sub, Brush back)
        {
            StackPanel s = new StackPanel();
            s.Children.Add(Caps(label, BA(215, 0xffffff)));
            value.Foreground = Brushes.White; value.FontSize = 24; value.FontWeight = FontWeights.Bold;
            s.Children.Add(value);
            sub.Foreground = BA(210, 0xffffff); sub.FontSize = 12.5; sub.Margin = new Thickness(0, 2, 0, 0);
            s.Children.Add(sub);
            Border b = new Border();
            b.Background = back; b.CornerRadius = new CornerRadius(12); b.Padding = new Thickness(20, 16, 20, 16);
            b.Effect = Shadow(); b.Child = s;
            return b;
        }

        // Durum etiketi (yesil Cevrimici, mor Oturumda...)
        public static Border Badge(string text, Brush fg, Brush bg)
        {
            Border b = new Border();
            b.CornerRadius = new CornerRadius(10); b.Padding = new Thickness(9, 2, 9, 3); b.Background = bg;
            b.VerticalAlignment = VerticalAlignment.Center;
            TextBlock t = Tx(text, 12, fg, true);
            b.Child = t;
            return b;
        }

        public static System.Windows.Shapes.Ellipse Dot(Brush fill, double size)
        {
            System.Windows.Shapes.Ellipse e = new System.Windows.Shapes.Ellipse();
            e.Width = size; e.Height = size; e.Fill = fill; e.VerticalAlignment = VerticalAlignment.Center;
            return e;
        }

        // Bas harfli yuvarlak avatar
        public static Border Avatar(string name, double size)
        {
            Border b = new Border();
            b.Width = size; b.Height = size; b.CornerRadius = new CornerRadius(size / 2);
            int h = 0; foreach (char c in name ?? "") h = h * 31 + c;
            Brush[] g = { Blue, Purple, Green, Hot };
            b.Background = g[Math.Abs(h % g.Length)];
            string ini = string.IsNullOrEmpty(name) ? "?" : name.Substring(0, 1).ToUpper(new System.Globalization.CultureInfo("tr-TR"));
            TextBlock t = Tx(ini, size * 0.42, Brushes.White, true);
            t.HorizontalAlignment = HorizontalAlignment.Center; t.VerticalAlignment = VerticalAlignment.Center;
            b.Child = t;
            return b;
        }
    }

    // Yuvarlak koseli dugme. Turler: hot (turuncu-pembe), blue, outline, ghost, side (yan menu)
    internal class Pill : Border
    {
        public event Action Click;
        readonly TextBlock label, icon;
        readonly StackPanel row;
        string kind;
        bool enabled = true, down;

        public Pill(string text, string glyph, string kind)
        {
            CornerRadius = new CornerRadius(8);
            Padding = new Thickness(14, 7, 14, 8);
            Cursor = Cursors.Hand;
            row = new StackPanel(); row.Orientation = Orientation.Horizontal; row.HorizontalAlignment = HorizontalAlignment.Center;
            icon = T.Ic(glyph ?? "", 13, Brushes.White); icon.Margin = new Thickness(0, 1, 7, 0);
            if (glyph == null) icon.Visibility = Visibility.Collapsed;
            label = T.Tx(text, 13.5, Brushes.White, true); label.VerticalAlignment = VerticalAlignment.Center;
            if (string.IsNullOrEmpty(text)) { label.Visibility = Visibility.Collapsed; icon.Margin = new Thickness(0, 1, 0, 0); }
            row.Children.Add(icon); row.Children.Add(label);
            Child = row;
            SetKind(kind);
            MouseEnter += delegate { Paint(true); };
            MouseLeave += delegate { Paint(false); down = false; };
            MouseLeftButtonDown += delegate (object s, MouseButtonEventArgs e) { down = true; e.Handled = true; };
            MouseLeftButtonUp += delegate (object s, MouseButtonEventArgs e)
            {
                if (!down || !enabled) return;
                down = false; e.Handled = true;
                if (Click != null) Click();
            };
        }

        public string Text { get { return label.Text; } set { label.Text = value; } }
        public string Glyph { set { icon.Text = value; } }
        public double FontSizeText { set { label.FontSize = value; icon.FontSize = value - 0.5; } }

        public bool Enabled
        {
            get { return enabled; }
            set { enabled = value; Cursor = value ? Cursors.Hand : Cursors.Arrow; SetKind(kind); }
        }

        public void SetKind(string k)
        {
            kind = k;
            Effect = null; BorderThickness = new Thickness(0);
            Brush fg = Brushes.White;
            if (k == "outline") { BorderThickness = new Thickness(1); BorderBrush = T.Line; fg = T.Ink; }
            else if (k == "ghost") fg = T.Accent;
            else if (k == "side") fg = T.SideFg;
            else if (k == "hot" && enabled) Effect = T.Glow(0xff3d7f);
            label.Foreground = fg; icon.Foreground = k == "outline" ? T.Accent : fg;
            Paint(false);
        }

        void Paint(bool over)
        {
            over = over && enabled;
            Opacity = enabled ? (kind == "hot" && over ? 0.9 : 1) : 0.42;
            if (kind == "hot") Background = T.Hot;
            else if (kind == "blue") { Background = over ? T.B(0x1a55d4) : (Brush)T.Accent; }
            else if (kind == "violet") { Background = over ? T.B(0x6a30d8) : (Brush)T.Violet; }
            else if (kind == "outline") Background = over ? T.Soft : Brushes.White;
            else if (kind == "ghost") Background = over ? T.Soft : Brushes.Transparent;
            else if (kind == "side") Background = over ? T.SideHover : Brushes.Transparent;
        }
    }

    // Kenarli, yuvarlak metin kutusu (bos iken soluk ipucu)
    internal class Field : Border
    {
        public readonly TextBox Box;
        readonly TextBlock hint;

        public Field(string placeholder)
        {
            CornerRadius = new CornerRadius(8); BorderThickness = new Thickness(1); BorderBrush = T.Line; Background = Brushes.White;
            Grid g = new Grid();
            Box = new TextBox();
            Box.BorderThickness = new Thickness(0); Box.Background = Brushes.Transparent; Box.FontFamily = T.Font; Box.FontSize = 14;
            Box.Foreground = T.Ink; Box.Padding = new Thickness(8, 6, 8, 7); Box.VerticalContentAlignment = VerticalAlignment.Center;
            hint = T.Tx(placeholder ?? "", 14, T.Dim, false); hint.Margin = new Thickness(11, 0, 8, 0); hint.VerticalAlignment = VerticalAlignment.Center;
            hint.IsHitTestVisible = false; hint.Opacity = 0.8;
            g.Children.Add(hint); g.Children.Add(Box);
            Child = g;
            Box.TextChanged += delegate { hint.Visibility = Box.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed; };
            Box.GotKeyboardFocus += delegate { BorderBrush = T.Accent; };
            Box.LostKeyboardFocus += delegate { BorderBrush = T.Line; };
        }
    }

    // Acik/kapali anahtar
    internal class Toggle : Border
    {
        public event Action<bool> Changed;
        readonly System.Windows.Shapes.Ellipse knob;
        bool on;

        public Toggle(bool value)
        {
            Width = 42; Height = 24; CornerRadius = new CornerRadius(12); Cursor = Cursors.Hand;
            knob = T.Dot(Brushes.White, 18); knob.Margin = new Thickness(3, 0, 3, 0);
            Child = knob;
            Set(value);
            MouseLeftButtonUp += delegate { Set(!on); if (Changed != null) Changed(on); };
        }

        public bool On { get { return on; } }

        public void Set(bool v)
        {
            on = v;
            Background = v ? (Brush)T.Accent : T.Off;
            knob.HorizontalAlignment = v ? HorizontalAlignment.Right : HorizontalAlignment.Left;
        }
    }

    // Tiklanabilir satir (liste ogeleri icin): uzerine gelince hafif zemin, secilince mavi ton
    internal class Row : Border
    {
        public event Action Click, DoubleClick;
        public event Action<Point> RightClick;
        bool selected;
        public object Data;

        public Row(UIElement child)
        {
            CornerRadius = new CornerRadius(10); Padding = new Thickness(12, 9, 12, 9); Cursor = Cursors.Hand;
            Background = Brushes.Transparent; Child = child;
            MouseEnter += delegate { if (!selected) Background = T.Soft; };
            MouseLeave += delegate { if (!selected) Background = Brushes.Transparent; };
            MouseLeftButtonUp += delegate (object s, MouseButtonEventArgs e) { if (Click != null) Click(); };
            MouseLeftButtonDown += delegate (object s, MouseButtonEventArgs e) { if (e.ClickCount == 2 && DoubleClick != null) DoubleClick(); };
            MouseRightButtonUp += delegate (object s, MouseButtonEventArgs e) { e.Handled = true; if (RightClick != null) RightClick(e.GetPosition(this)); };
        }

        public bool Selected
        {
            get { return selected; }
            set { selected = value; Background = value ? T.BA(26, 0x1f63f0) : (IsMouseOver ? (Brush)T.Soft : Brushes.Transparent); }
        }
    }
}
