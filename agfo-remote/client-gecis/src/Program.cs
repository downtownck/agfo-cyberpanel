// AGFO Remote istemcisi - giris noktasi
using System;
using System.Net;
using System.Threading;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal static class Program
    {
        public const string Version = "1.8.2";

        [STAThread]
        static void Main(string[] args)
        {
            bool created;
            using (Mutex mx = new Mutex(true, "AGFORemoteClient", out created))
            {
                if (!created)
                {
                    MessageBox.Show("AGFO Remote zaten açık. Saatin yanındaki simgeye çift tıklayın.", "AGFO Remote");
                    return;
                }
                try { Native.SetProcessDPIAware(); } catch { }
                try { ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072; } catch { } // TLS 1.2
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Config cfg = Config.Load();
                if (cfg == null)
                {
                    MessageBox.Show("agfo-remote.json bulunamadı ya da eksik. Paketi kişisel linkinizden yeniden indirin.", "AGFO Remote");
                    return;
                }
                bool hidden = args.Length > 0 && args[0] == "/gizli";
                Application.Run(new MainForm(cfg, hidden));
            }
        }
    }
}
