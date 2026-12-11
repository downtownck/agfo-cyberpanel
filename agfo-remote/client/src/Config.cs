// AGFO Remote istemcisi - ayarlar (exe yanindaki agfo-remote.json)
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
        public string Token;
        public string Name;

        public static string Dir { get { return Path.GetDirectoryName(Application.ExecutablePath); } }

        public static Config Load()
        {
            string p = Path.Combine(Dir, "agfo-remote.json");
            if (!File.Exists(p)) return null;
            Dictionary<string, object> m = Json.Parse(File.ReadAllText(p, Encoding.UTF8));
            if (m == null) return null;
            Config c = new Config();
            c.Server = Json.Str(m, "server");
            c.Token = Json.Str(m, "token");
            c.Name = Json.Str(m, "name");
            if (c.Server.Length == 0 || c.Token.Length == 0) return null;
            return c;
        }
    }
}
