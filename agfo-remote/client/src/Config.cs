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

    // Bilgisayarin gorunen adini soran kucuk pencere
    internal class NameForm : Form
    {
        readonly TextBox box;
        public string Value { get { return box.Text.Trim(); } }

        public NameForm(string current, string caption = "Bu bilgisayarın adı")
        {
            Text = "AGFO Remote"; FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen; ClientSize = new System.Drawing.Size(360, 130);
            Font = new System.Drawing.Font("Segoe UI", 10f); BackColor = System.Drawing.Color.White; TopMost = true;
            Label l = new Label(); l.Text = caption; l.AutoSize = true; l.Location = new System.Drawing.Point(14, 14);
            l.Font = new System.Drawing.Font("Segoe UI", 10.5f, System.Drawing.FontStyle.Bold);
            box = new TextBox(); box.Text = current; box.MaxLength = 48; box.Location = new System.Drawing.Point(16, 44); box.Width = 328;
            Button ok = new Button(); ok.Text = "Kaydet"; ok.FlatStyle = FlatStyle.Flat; ok.FlatAppearance.BorderSize = 0;
            ok.BackColor = System.Drawing.Color.FromArgb(255, 95, 61); ok.ForeColor = System.Drawing.Color.White;
            ok.Size = new System.Drawing.Size(110, 32); ok.Location = new System.Drawing.Point(234, 86);
            ok.Click += delegate { if (Value.Length > 0) { DialogResult = DialogResult.OK; Close(); } };
            AcceptButton = ok;
            Controls.Add(l); Controls.Add(box); Controls.Add(ok);
        }
    }
}
