// AGFO Remote istemcisi - program simgesi: turuncu-pembe yuvarlak kare icinde ekran isareti (cizilerek uretilir)
using System;
using System.Drawing;
using System.Drawing.Drawing2D;

namespace AgfoRemote
{
    internal static class AppIcon
    {
        static Bitmap Draw(int n)
        {
            Bitmap b = new Bitmap(n, n);
            using (Graphics g = Graphics.FromImage(b))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);
                float r = n * 0.24f;
                using (GraphicsPath p = new GraphicsPath())
                {
                    p.AddArc(0, 0, r * 2, r * 2, 180, 90);
                    p.AddArc(n - 1 - r * 2, 0, r * 2, r * 2, 270, 90);
                    p.AddArc(n - 1 - r * 2, n - 1 - r * 2, r * 2, r * 2, 0, 90);
                    p.AddArc(0, n - 1 - r * 2, r * 2, r * 2, 90, 90);
                    p.CloseFigure();
                    using (LinearGradientBrush br = new LinearGradientBrush(new Point(0, 0), new Point(n, n), Color.FromArgb(255, 95, 61), Color.FromArgb(255, 61, 127)))
                        g.FillPath(br, p);
                }
                // ekran
                float w = n * 0.56f, h = n * 0.36f, x = (n - w) / 2, y = n * 0.22f;
                using (Pen pen = new Pen(Color.White, Math.Max(1.5f, n * 0.07f)))
                {
                    g.DrawRectangle(pen, x, y, w, h);
                    g.DrawLine(pen, n / 2f, y + h, n / 2f, y + h + n * 0.12f);
                    g.DrawLine(pen, n * 0.34f, y + h + n * 0.14f, n * 0.66f, y + h + n * 0.14f);
                }
            }
            return b;
        }

        public static Icon TrayIcon()
        {
            using (Bitmap b = Draw(32)) return Icon.FromHandle(b.GetHicon());
        }

        // Derlemede /win32icon icin cok boyutlu .ico yazar (PNG girdili; Vista ve sonrasi)
        public static void WriteIco(string path)
        {
            int[] sizes = { 16, 20, 24, 32, 40, 48, 64, 128, 256 };
            byte[][] pngs = new byte[sizes.Length][];
            for (int i = 0; i < sizes.Length; i++)
                using (Bitmap b = Draw(sizes[i]))
                using (System.IO.MemoryStream ms = new System.IO.MemoryStream())
                { b.Save(ms, System.Drawing.Imaging.ImageFormat.Png); pngs[i] = ms.ToArray(); }
            using (System.IO.BinaryWriter w = new System.IO.BinaryWriter(System.IO.File.Create(path)))
            {
                w.Write((short)0); w.Write((short)1); w.Write((short)sizes.Length);
                int off = 6 + 16 * sizes.Length;
                for (int i = 0; i < sizes.Length; i++)
                {
                    w.Write((byte)(sizes[i] >= 256 ? 0 : sizes[i])); w.Write((byte)(sizes[i] >= 256 ? 0 : sizes[i]));
                    w.Write((byte)0); w.Write((byte)0); w.Write((short)1); w.Write((short)32);
                    w.Write(pngs[i].Length); w.Write(off); off += pngs[i].Length;
                }
                for (int i = 0; i < sizes.Length; i++) w.Write(pngs[i]);
            }
        }

        public static System.Windows.Media.ImageSource Image()
        {
            using (Bitmap b = Draw(64))
            {
                System.IO.MemoryStream ms = new System.IO.MemoryStream();
                b.Save(ms, System.Drawing.Imaging.ImageFormat.Png);
                ms.Position = 0;
                return System.Windows.Media.Imaging.BitmapFrame.Create(ms, System.Windows.Media.Imaging.BitmapCreateOptions.None, System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
            }
        }
    }
}
