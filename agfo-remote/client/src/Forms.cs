// AGFO Remote istemcisi - pencere icindeki oturum sayfalari: uzak dosyalar, uzak komut satiri; ortak arayuz yardimcilari
using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

namespace AgfoRemote
{
    internal static class Ui
    {
        public static readonly Color Ink = Color.FromArgb(31, 37, 71);
        public static readonly Color Violet = Color.FromArgb(90, 69, 240);
        public static readonly Color Orange = Color.FromArgb(255, 95, 61);
        public static readonly Color Ok = Color.FromArgb(15, 123, 92);
        public static readonly Color Dim = Color.FromArgb(110, 116, 150);
        public static readonly Color Head = Color.FromArgb(43, 26, 107);
        public static readonly Color Side = Color.FromArgb(243, 244, 250);
        public static readonly Color Card = Color.FromArgb(240, 241, 248);
        public static readonly Color Line = Color.FromArgb(225, 229, 245);
        public static readonly Color Disabled = Color.FromArgb(200, 203, 220);

        public static Button Btn(string text, Color back, int w)
        {
            Button b = new Button();
            b.Text = text; b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0;
            b.BackColor = back; b.ForeColor = Color.White; b.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            b.Size = new Size(w, 30); b.Margin = new Padding(6, 0, 0, 0); b.Cursor = Cursors.Hand;
            b.Tag = back;
            b.EnabledChanged += delegate { b.BackColor = b.Enabled ? (Color)b.Tag : Disabled; };
            return b;
        }

        public static Label Title(string text)
        {
            Label l = new Label(); l.Text = text; l.AutoSize = true; l.ForeColor = Ink;
            l.Font = new Font("Segoe UI", 15f); l.Margin = new Padding(0, 0, 0, 10);
            return l;
        }

        public static Label Small(string text, bool bold)
        {
            Label l = new Label(); l.Text = text; l.AutoSize = true; l.ForeColor = bold ? Ink : Dim;
            l.Font = new Font("Segoe UI", 9.5f, bold ? FontStyle.Bold : FontStyle.Regular);
            return l;
        }

        public static LinkLabel Link(string text)
        {
            LinkLabel l = new LinkLabel(); l.Text = text; l.AutoSize = true;
            l.LinkBehavior = LinkBehavior.NeverUnderline; l.LinkColor = Violet; l.ActiveLinkColor = Orange;
            l.Font = new Font("Segoe UI", 10f);
            return l;
        }

        // Sayfa basligi + sagda dugmeler
        public static Panel PageHead(string text, out Label label, params Control[] right)
        {
            Panel p = new Panel(); p.Dock = DockStyle.Top; p.Height = 56; p.BackColor = Color.White; p.Padding = new Padding(20, 12, 16, 8);
            label = Title(text); label.Location = new Point(20, 12);
            p.Controls.Add(label);
            FlowLayoutPanel f = new FlowLayoutPanel(); f.Dock = DockStyle.Right; f.AutoSize = true; f.FlowDirection = FlowDirection.LeftToRight;
            f.WrapContents = false; f.Padding = new Padding(0, 4, 0, 0);
            foreach (Control c in right) f.Controls.Add(c);
            p.Controls.Add(f);
            return p;
        }

        public static object[] Arr(Dictionary<string, object> m, string k)
        {
            object v; if (m == null || !m.TryGetValue(k, out v) || v == null) return new object[0];
            if (v is object[]) return (object[])v;
            if (v is ArrayList) return ((ArrayList)v).ToArray();
            return new object[0];
        }
    }

    // ---------------- Uzak dosyalar (izinli oturum) ----------------
    internal class FilesForm : UserControl, ISessionView
    {
        readonly Hub hub;
        readonly TextBox pathBox, folderName;
        readonly Panel folderRow;
        readonly ListView list;
        readonly Label status;
        readonly Transfers tx;
        readonly Dictionary<string, string> saveAs = new Dictionary<string, string>();
        string current = "";

        public FilesForm(Hub h, string peer, Action onEnd)
        {
            hub = h;
            BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            Button end = Ui.Btn("Bitir", Ui.Orange, 80); end.Click += delegate { onEnd(); };
            Label hl; Panel head = Ui.PageHead(peer + " · Dosyalar", out hl, end);

            Panel nav = new Panel(); nav.Dock = DockStyle.Top; nav.Height = 44; nav.Padding = new Padding(20, 6, 16, 6); nav.BackColor = Ui.Side;
            Button up = Ui.Btn("Yukarı", Ui.Violet, 80); up.Dock = DockStyle.Left; up.Click += delegate { Up(); };
            Button go = Ui.Btn("Git", Ui.Violet, 60); go.Dock = DockStyle.Right; go.Click += delegate { Open(pathBox.Text.Trim()); };
            pathBox = new TextBox(); pathBox.Dock = DockStyle.Fill; pathBox.Font = new Font("Segoe UI", 10.5f);
            pathBox.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; Open(pathBox.Text.Trim()); } };
            Panel pad = new Panel(); pad.Dock = DockStyle.Fill; pad.Padding = new Padding(8, 3, 8, 0); pad.Controls.Add(pathBox);
            nav.Controls.Add(pad); nav.Controls.Add(go); nav.Controls.Add(up);

            folderRow = new Panel(); folderRow.Dock = DockStyle.Top; folderRow.Height = 42; folderRow.Padding = new Padding(20, 6, 16, 6); folderRow.Visible = false;
            Button mkOk = Ui.Btn("Oluştur", Ui.Violet, 84); mkOk.Dock = DockStyle.Right; mkOk.Click += delegate { NewFolder(); };
            Button mkNo = Ui.Btn("Vazgeç", Ui.Disabled, 84); mkNo.ForeColor = Ui.Ink; mkNo.Dock = DockStyle.Right; mkNo.Click += delegate { folderRow.Visible = false; };
            folderName = new TextBox(); folderName.Dock = DockStyle.Fill; folderName.Font = new Font("Segoe UI", 10.5f);
            folderName.KeyDown += delegate (object s, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; NewFolder(); } };
            Label fl = Ui.Small("Klasör adı", true); fl.Dock = DockStyle.Left; fl.Padding = new Padding(0, 6, 8, 0);
            Panel fpad = new Panel(); fpad.Dock = DockStyle.Fill; fpad.Padding = new Padding(0, 2, 8, 0); fpad.Controls.Add(folderName);
            folderRow.Controls.Add(fpad); folderRow.Controls.Add(fl); folderRow.Controls.Add(mkNo); folderRow.Controls.Add(mkOk);

            list = new ListView(); list.View = View.Details; list.FullRowSelect = true; list.Dock = DockStyle.Fill;
            list.BorderStyle = BorderStyle.None; list.HideSelection = false; list.MultiSelect = false;
            list.Columns.Add("Ad", 380); list.Columns.Add("Boyut", 100); list.Columns.Add("Değişiklik", 150);
            list.DoubleClick += delegate { OpenSelected(); };

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 50; foot.BackColor = Ui.Side; foot.Padding = new Padding(20, 10, 16, 10);
            FlowLayoutPanel bar = new FlowLayoutPanel(); bar.Dock = DockStyle.Right; bar.AutoSize = true; bar.WrapContents = false;
            Button re = Ui.Btn("Yenile", Ui.Violet, 80); re.Click += delegate { Open(current); };
            Button mk = Ui.Btn("Yeni klasör", Ui.Violet, 110); mk.Click += delegate { if (current.Length == 0) { Status("Önce bir klasör açın", true); return; } folderName.Text = ""; folderRow.Visible = true; folderName.Focus(); };
            Button put = Ui.Btn("Yükle", Ui.Violet, 80); put.Click += delegate { Upload(); };
            Button get = Ui.Btn("İndir", Ui.Violet, 80); get.Click += delegate { Download(); };
            bar.Controls.Add(re); bar.Controls.Add(mk); bar.Controls.Add(put); bar.Controls.Add(get);
            status = new Label(); status.Dock = DockStyle.Fill; status.ForeColor = Ui.Dim; status.TextAlign = ContentAlignment.MiddleLeft;
            foot.Controls.Add(status); foot.Controls.Add(bar);

            Controls.Add(list); Controls.Add(folderRow); Controls.Add(nav); Controls.Add(foot); Controls.Add(head);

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

        void Status(string t, bool bad) { status.Text = t; status.ForeColor = bad ? Ui.Orange : Ui.Dim; }

        void Open(string p) { Status("Açılıyor…", false); hub.SendJson(Json.Make("t", "op", "o", "ls", "path", p)); }

        void Up()
        {
            if (current.Length == 0) return;
            string t = current.TrimEnd('\\', '/'), parent = null;
            if (t.Length > 0 && !t.EndsWith(":")) { try { parent = Path.GetDirectoryName(t); } catch { } }
            Open(parent ?? "");
        }

        void OpenSelected()
        {
            if (list.SelectedItems.Count == 0) return;
            Dictionary<string, object> it = (Dictionary<string, object>)list.SelectedItems[0].Tag;
            if (Json.Bool(it, "d")) Open(Json.Str(it, "p")); else Download();
        }

        void Download()
        {
            if (list.SelectedItems.Count == 0) { Status("Bir dosya seçin", true); return; }
            Dictionary<string, object> it = (Dictionary<string, object>)list.SelectedItems[0].Tag;
            if (Json.Bool(it, "d")) { Status("Klasör indirilemez; bir dosya seçin", true); return; }
            using (SaveFileDialog d = new SaveFileDialog())
            {
                d.FileName = Json.Str(it, "n");
                d.InitialDirectory = Transfers.DownloadDir();
                try { Directory.CreateDirectory(d.InitialDirectory); } catch { }
                if (d.ShowDialog(FindForm()) != DialogResult.OK) return;
                string fid = Guid.NewGuid().ToString("N");
                saveAs[fid] = d.FileName;
                if (File.Exists(d.FileName)) { try { File.Delete(d.FileName); } catch { } }
                hub.SendJson(Json.Make("t", "op", "o", "get", "path", Json.Str(it, "p"), "fid", fid));
                Status("İndirme başlıyor…", false);
            }
        }

        void Upload()
        {
            if (current.Length == 0) { Status("Önce bir klasör açın", true); return; }
            using (OpenFileDialog d = new OpenFileDialog())
            {
                d.Multiselect = true;
                if (d.ShowDialog(FindForm()) != DialogResult.OK) return;
                foreach (string f in d.FileNames)
                {
                    try { tx.SendFile(f, null, Json.Make("dir", current)); }
                    catch (Exception ex) { Status(Path.GetFileName(f) + ": " + ex.Message, true); }
                }
            }
        }

        void NewFolder()
        {
            string n = folderName.Text.Trim();
            if (n.Length == 0) return;
            folderRow.Visible = false;
            hub.SendJson(Json.Make("t", "op", "o", "mkdir", "path", Path.Combine(current, Transfers.SafeName(n))));
        }

        public void OnReply(Dictionary<string, object> m)
        {
            if (tx.Handle(m)) return;
            string o = Json.Str(m, "o");
            if (o == "err") { Status(Json.Str(m, "msg"), true); return; }
            if (o != "ls") return;
            current = Json.Str(m, "path"); pathBox.Text = current;
            list.BeginUpdate(); list.Items.Clear();
            int n = 0;
            foreach (object x in Ui.Arr(m, "items"))
            {
                Dictionary<string, object> it = x as Dictionary<string, object>; if (it == null) continue;
                bool dir = Json.Bool(it, "d");
                ListViewItem li = new ListViewItem(Json.Str(it, "n"));
                long size = 0; long.TryParse(Json.Str(it, "s"), out size);
                li.SubItems.Add(dir ? "" : Transfers.Size(size)); li.SubItems.Add(Json.Str(it, "m"));
                li.Tag = it; if (dir) li.ForeColor = Ui.Violet;
                list.Items.Add(li); n++;
            }
            list.EndUpdate();
            Status(n + " öğe", false);
        }

        public void OnFrame(byte[] data) { }

        public void CloseByServer(string reason) { tx.CancelAll(); Dispose(); }
    }

    // ---------------- Uzak komut satiri (izinli oturum) ----------------
    internal class ShellForm : UserControl, ISessionView
    {
        readonly Hub hub;
        readonly TextBox log, input;
        readonly Label prompt;
        readonly Button stop;
        readonly List<string> history = new List<string>();
        int hpos;

        public ShellForm(Hub h, string peer, Action onEnd)
        {
            hub = h;
            BackColor = Color.White; Font = new Font("Segoe UI", 10f);
            stop = Ui.Btn("Durdur", Ui.Violet, 90); stop.Enabled = false;
            stop.Click += delegate { hub.SendJson(Json.Make("t", "op", "o", "kill")); };
            Button end = Ui.Btn("Bitir", Ui.Orange, 80); end.Click += delegate { onEnd(); };
            Label hl; Panel head = Ui.PageHead(peer + " · Komut satırı", out hl, stop, end);

            log = new TextBox(); log.Multiline = true; log.ReadOnly = true; log.ScrollBars = ScrollBars.Both; log.WordWrap = false;
            log.Dock = DockStyle.Fill; log.BorderStyle = BorderStyle.None; log.BackColor = Color.White; log.ForeColor = Ui.Ink;
            log.Font = new Font("Consolas", 10f); log.MaxLength = 0;
            Panel logPad = new Panel(); logPad.Dock = DockStyle.Fill; logPad.Padding = new Padding(20, 4, 8, 4); logPad.BackColor = Color.White; logPad.Controls.Add(log);

            Panel foot = new Panel(); foot.Dock = DockStyle.Bottom; foot.Height = 44; foot.BackColor = Ui.Side; foot.Padding = new Padding(20, 9, 16, 8);
            prompt = new Label(); prompt.Dock = DockStyle.Left; prompt.AutoSize = true; prompt.ForeColor = Ui.Violet;
            prompt.Font = new Font("Consolas", 10f, FontStyle.Bold); prompt.Text = "PS> "; prompt.Padding = new Padding(0, 3, 4, 0);
            input = new TextBox(); input.Dock = DockStyle.Fill; input.Font = new Font("Consolas", 10.5f); input.BorderStyle = BorderStyle.FixedSingle;
            input.KeyDown += OnKey;
            foot.Controls.Add(input); foot.Controls.Add(prompt);

            Controls.Add(logPad); Controls.Add(foot); Controls.Add(head);
            Append("PowerShell · klasör (cd) korunur · uzun komutu Durdur keser");
        }

        public void FocusInput() { input.Focus(); }

        void OnKey(object s, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Enter)
            {
                e.SuppressKeyPress = true;
                string c = input.Text;
                if (c.Trim().Length == 0) return;
                if (c.Trim() == "cls" || c.Trim() == "clear") { log.Clear(); input.Clear(); return; }
                Append(prompt.Text + c);
                hub.SendJson(Json.Make("t", "op", "o", "in", "s", c));
                history.Add(c); hpos = history.Count; input.Clear();
                stop.Enabled = true;
            }
            else if (e.KeyCode == Keys.Up && history.Count > 0) { e.SuppressKeyPress = true; hpos = Math.Max(0, hpos - 1); input.Text = history[hpos]; input.SelectionStart = input.TextLength; }
            else if (e.KeyCode == Keys.Down && history.Count > 0) { e.SuppressKeyPress = true; hpos = Math.Min(history.Count, hpos + 1); input.Text = hpos < history.Count ? history[hpos] : ""; input.SelectionStart = input.TextLength; }
        }

        void Append(string line)
        {
            if (log.TextLength > 400000) log.Text = log.Text.Substring(log.TextLength - 200000);
            log.AppendText((log.TextLength > 0 ? "\r\n" : "") + line);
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

        public void CloseByServer(string reason) { Dispose(); }
    }
}
