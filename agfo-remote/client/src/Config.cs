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
        public string Secret;   // bilgisayar kimliginin gizli anahtari (sunucu ilk geleni kaydeder)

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
                    c.Secret = Json.Str(d, "sec");
                }
            }
            catch { }
            if (string.IsNullOrEmpty(c.Id)) { c.Id = Guid.NewGuid().ToString("N"); c.SaveDevice(); }
            if (string.IsNullOrEmpty(c.Secret)) { c.Secret = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N"); c.SaveDevice(); }
            return c;
        }

        public void SaveDevice()
        {
            try { File.WriteAllText(DevicePath, Json.Write(Json.Make("id", Id, "name", DeviceName ?? "", "sec", Secret ?? "")), Encoding.UTF8); } catch { }
        }

        public static string DefaultName()
        {
            string u = Environment.UserName ?? "";
            return u.Length > 0 ? u : Environment.MachineName;
        }
    }

    // Guvenilir bilgisayarlar: bu bilgisayara izin sormadan baglanabilecek bilgisayar kimlikleri (guvenilir.json).
    // Karar yalnizca bu bilgisayarda verilir; sunucunun "verified" dedigi (kimligini kanitlamis) istekler icin gecerlidir.
    internal static class Trust
    {
        static string FilePath { get { return Path.Combine(Config.Dir, "guvenilir.json"); } }
        static HashSet<string> cache;

        static HashSet<string> Load()
        {
            if (cache != null) return cache;
            cache = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            try
            {
                object o = Json.ParseAny(File.ReadAllText(FilePath, Encoding.UTF8));
                System.Collections.IEnumerable e = o as System.Collections.IEnumerable;
                if (e != null && !(o is string)) foreach (object x in e) if (x != null) cache.Add(Convert.ToString(x));
            }
            catch { }
            return cache;
        }

        public static bool Has(string id) { return !string.IsNullOrEmpty(id) && Load().Contains(id); }
        public static bool Any() { return Load().Count > 0; }

        public static void Set(string id, bool on)
        {
            if (string.IsNullOrEmpty(id)) return;
            HashSet<string> h = Load();
            if (on) h.Add(id); else h.Remove(id);
            try { File.WriteAllText(FilePath, Json.Write(new List<string>(h)), Encoding.UTF8); } catch { }
        }
    }
}
