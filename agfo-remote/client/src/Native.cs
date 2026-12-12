// AGFO Remote istemcisi - Windows API cagrilari (SendInput, DPI, ekran yakalama disi tutma)
using System;
using System.Runtime.InteropServices;

namespace AgfoRemote
{
    internal static class Native
    {
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] public static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint affinity);
        [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(int dwProcessId);
        [DllImport("user32.dll", SetLastError = true)] static extern uint SendInput(uint n, INPUT[] inputs, int size);

        public const uint WDA_EXCLUDEFROMCAPTURE = 0x11;

        const uint INPUT_MOUSE = 0, INPUT_KEYBOARD = 1;
        const uint MOUSEEVENTF_MOVE = 0x0001, MOUSEEVENTF_LEFTDOWN = 0x0002, MOUSEEVENTF_LEFTUP = 0x0004,
            MOUSEEVENTF_RIGHTDOWN = 0x0008, MOUSEEVENTF_RIGHTUP = 0x0010, MOUSEEVENTF_MIDDLEDOWN = 0x0020,
            MOUSEEVENTF_MIDDLEUP = 0x0040, MOUSEEVENTF_WHEEL = 0x0800, MOUSEEVENTF_ABSOLUTE = 0x8000;
        const uint KEYEVENTF_EXTENDEDKEY = 0x0001, KEYEVENTF_KEYUP = 0x0002;

        [StructLayout(LayoutKind.Sequential)]
        struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
        [StructLayout(LayoutKind.Sequential)]
        struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
        [StructLayout(LayoutKind.Explicit)]
        struct InputUnion { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
        [StructLayout(LayoutKind.Sequential)]
        struct INPUT { public uint type; public InputUnion u; }

        static void Send(INPUT i) { SendInput(1, new INPUT[] { i }, Marshal.SizeOf(typeof(INPUT))); }

        // x, y: birincil ekranda 0..65535
        public static void MouseMove(int x, int y)
        {
            INPUT i = new INPUT(); i.type = INPUT_MOUSE;
            i.u.mi.dx = Clamp(x); i.u.mi.dy = Clamp(y); i.u.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE;
            Send(i);
        }

        // b: 0 sol, 1 sag, 2 orta
        public static void MouseButton(int b, bool down)
        {
            uint f;
            if (b == 1) f = down ? MOUSEEVENTF_RIGHTDOWN : MOUSEEVENTF_RIGHTUP;
            else if (b == 2) f = down ? MOUSEEVENTF_MIDDLEDOWN : MOUSEEVENTF_MIDDLEUP;
            else f = down ? MOUSEEVENTF_LEFTDOWN : MOUSEEVENTF_LEFTUP;
            INPUT i = new INPUT(); i.type = INPUT_MOUSE; i.u.mi.dwFlags = f;
            Send(i);
        }

        public static void Wheel(int delta)
        {
            INPUT i = new INPUT(); i.type = INPUT_MOUSE; i.u.mi.dwFlags = MOUSEEVENTF_WHEEL;
            i.u.mi.mouseData = unchecked((uint)delta);
            Send(i);
        }

        public static void Key(int vk, bool down)
        {
            if (vk <= 0 || vk > 254) return;
            INPUT i = new INPUT(); i.type = INPUT_KEYBOARD;
            i.u.ki.wVk = (ushort)vk;
            uint f = down ? 0 : KEYEVENTF_KEYUP;
            if (IsExtended(vk)) f |= KEYEVENTF_EXTENDEDKEY;
            i.u.ki.dwFlags = f;
            Send(i);
        }

        static bool IsExtended(int vk)
        {
            return (vk >= 0x21 && vk <= 0x28) || vk == 0x2D || vk == 0x2E || vk == 0x5B || vk == 0x5C ||
                   vk == 0x5D || vk == 0x6F || vk == 0x90 || vk == 0xA3 || vk == 0xA5 || vk == 0x2C;
        }

        static int Clamp(int v) { return v < 0 ? 0 : (v > 65535 ? 65535 : v); }

        [DllImport("user32.dll")] public static extern bool FlashWindow(IntPtr hWnd, bool invert);
        [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr hWnd, int index);
        [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr hWnd, int index, int value);
    }
}
