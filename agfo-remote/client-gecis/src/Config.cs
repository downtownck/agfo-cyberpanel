// AGFO Remote istemcisi - ayarlar
// agfo-remote.json (pakette gelir): sunucu + ekip anahtari. Eski paketlerde "token" alani anahtar yerine gecer.
// cihaz.json (ilk acilista olusur): bu bilgisayarin kalici kimligi ve gorunen adi.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal class Config
    {
        public string Server;
        public string Key;
        public string Id;
        public string DeviceName;

        public static string Dir { get { return Path.GetDirectoryName(Application.ExecutablePath); } }
        static string DevicePath { get { return Path.Combine(Dir, "cihaz.json"); } }

        public static Config Load()
        {
            string p = Path.Combine(Dir, "agfo-remote.json");
            if (!File.Exists(p)) return null;
            Dictionary<string, object> m = Json.Parse(File.ReadAllText(p, Encoding.UTF8));
            if (m == null) return null;
            Config c = new Config();
            c.Server = Json.Str(m, "server");
            c.Key = Json.Str(m, "key");
            if (c.Key.Length == 0) c.Key = Json.Str(m, "token");
            if (c.Server.Length == 0 || c.Key.Length == 0) return null;
            try
            {
                if (File.Exists(DevicePath))
                {
                    Dictionary<string, object> d = Json.Parse(File.ReadAllText(DevicePath, Encoding.UTF8));
                    c.Id = Json.Str(d, "id");
                    c.DeviceName = Json.Str(d, "name");
                }
            }
            catch { }
            if (string.IsNullOrEmpty(c.Id)) { c.Id = Guid.NewGuid().ToString("N"); c.SaveDevice(); }
            return c;
        }

        public void SaveDevice()
        {
            try { File.WriteAllText(DevicePath, Json.Write(Json.Make("id", Id, "name", DeviceName ?? "")), Encoding.UTF8); } catch { }
        }

        public static string DefaultName()
        {
            string u = Environment.UserName ?? "";
            return u.Length > 0 ? u : Environment.MachineName;
        }
    }
}
