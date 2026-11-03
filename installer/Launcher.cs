using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("声桥 VoiceBridge")]
[assembly: AssemblyProduct("TkTranslator")]
[assembly: AssemblyDescription("声桥实时语音翻译")]
[assembly: AssemblyVersion("0.9.1.0")]
[assembly: AssemblyFileVersion("0.9.1.0")]

internal static class Launcher
{
    [STAThread]
    private static int Main()
    {
        Application.EnableVisualStyles();
        bool created;
        using (var mutex = new Mutex(true, @"Local\TkTranslator.Application", out created))
        {
            if (!created)
            {
                MessageBox.Show("声桥已在运行，请从任务栏打开现有窗口。", "声桥");
                return 0;
            }
            try
            {
                string folder = AppDomain.CurrentDomain.BaseDirectory;
                string python = Path.Combine(folder, @"runtime\python.exe");
                string bootstrap = Path.Combine(folder, "portable_bootstrap.py");
                if (!File.Exists(python) || !File.Exists(bootstrap))
                {
                    MessageBox.Show("安装文件不完整，请重新运行安装包。", "声桥", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return 2;
                }
                var options = new ProcessStartInfo(python, "-I -B \"" + bootstrap + "\" speech_app.py");
                options.WorkingDirectory = folder;
                options.UseShellExecute = false;
                options.CreateNoWindow = true;
                using (var process = Process.Start(options))
                {
                    if (process == null) return 3;
                    process.WaitForExit();
                    return process.ExitCode;
                }
            }
            catch
            {
                MessageBox.Show("无法启动声桥。请重新安装，或将运行记录交给维护人员。", "声桥", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            finally { mutex.ReleaseMutex(); }
        }
    }
}
