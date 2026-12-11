// AGFO Remote istemcisi - JSON yardimcilari (.NET Framework JavaScriptSerializer)
using System;
using System.Collections.Generic;
using System.Web.Script.Serialization;

namespace AgfoRemote
{
    internal static class Json
    {
        static readonly JavaScriptSerializer S = new JavaScriptSerializer();
        public static Dictionary<string, object> Parse(string s)
        {
            try { return S.Deserialize<Dictionary<string, object>>(s); } catch { return null; }
        }
        public static object ParseAny(string s) { try { return S.DeserializeObject(s); } catch { return null; } }
        public static string Write(object o) { return S.Serialize(o); }
        public static string Str(Dictionary<string, object> m, string k)
        {
            object v; return (m != null && m.TryGetValue(k, out v) && v != null) ? Convert.ToString(v) : "";
        }
        public static int Int(Dictionary<string, object> m, string k)
        {
            object v; if (m == null || !m.TryGetValue(k, out v) || v == null) return 0;
            try { return Convert.ToInt32(v); } catch { return 0; }
        }
        public static bool Bool(Dictionary<string, object> m, string k)
        {
            object v; if (m == null || !m.TryGetValue(k, out v) || v == null) return false;
            return v is bool ? (bool)v : false;
        }
        public static Dictionary<string, object> Obj(Dictionary<string, object> m, string k)
        {
            object v; return (m != null && m.TryGetValue(k, out v)) ? v as Dictionary<string, object> : null;
        }
        public static Dictionary<string, object> Make(params object[] kv)
        {
            Dictionary<string, object> d = new Dictionary<string, object>();
            for (int i = 0; i + 1 < kv.Length; i += 2) d[(string)kv[i]] = kv[i + 1];
            return d;
        }
    }
}
