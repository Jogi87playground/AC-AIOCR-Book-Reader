// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2026 Michał Chałupczak (@jogin87)
// Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("AC AIOCR Book Reader Uninstaller")]
[assembly: AssemblyDescription("Aquarius Codex — AC AIOCR Book Reader Uninstaller")]
[assembly: AssemblyCompany("Aquarius Codex")]
[assembly: AssemblyProduct("AC AIOCR Book Reader")]
[assembly: AssemblyVersion("2.2.0.0")]
[assembly: AssemblyFileVersion("2.2.0.0")]

namespace AquariusCodex.Uninstaller
{
    internal static class Program
    {
        private const string RegistryKeyPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AC_AIOCR_Book_Reader";

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        private static readonly Dictionary<string, Dictionary<string, string>> I18n =
            new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase)
            {
                { "pl", new Dictionary<string, string>
                {
                    { "title", "Deinstalacja — AC AIOCR Book Reader" },
                    { "ask", "Czy na pewno chcesz odinstalować program AC AIOCR Book Reader z tego komputera?\n\n(Pliki wynikowe użytkownika w folderze Wyniki pozostaną nienaruszone)." },
                    { "done", "Program AC AIOCR Book Reader został pomyślnie odinstalowany." },
                    { "running", "Zamknij najpierw otwarte okno AC AIOCR Book Reader i spróbuj ponownie." }
                }},
                { "en", new Dictionary<string, string>
                {
                    { "title", "Uninstall — AC AIOCR Book Reader" },
                    { "ask", "Are you sure you want to uninstall AC AIOCR Book Reader from your computer?\n\n(Your exported documents in the Wyniki folder will be preserved)." },
                    { "done", "AC AIOCR Book Reader has been uninstalled successfully." },
                    { "running", "Please close AC AIOCR Book Reader first and try again." }
                }},
                { "ru", new Dictionary<string, string>
                {
                    { "title", "Удаление — AC AIOCR Book Reader" },
                    { "ask", "Вы действительно хотите удалить AC AIOCR Book Reader с этого компьютера?\n\n(Ваши готовые файлы в папке Wyniki будут сохранены)." },
                    { "done", "Программа AC AIOCR Book Reader успешно удалена." },
                    { "running", "Пожалуйста, сначала закройте окно AC AIOCR Book Reader и повторите попытку." }
                }},
                { "zh", new Dictionary<string, string>
                {
                    { "title", "卸载 — AC AIOCR Book Reader" },
                    { "ask", "确定要从您的计算机卸载 AC AIOCR Book Reader 吗？\n\n（Wyniki 文件夹中导出的用户文档将被保留）。" },
                    { "done", "AC AIOCR Book Reader 已成功卸载。" },
                    { "running", "请先关闭正在运行的 AC AIOCR Book Reader 窗口，然后再试。" }
                }}
            };

        private static string DetectLanguage(string appDir)
        {
            try
            {
                string cfg = Path.Combine(appDir, "_cache", "ui_lang.json");
                if (File.Exists(cfg))
                {
                    string json = File.ReadAllText(cfg, Encoding.UTF8);
                    Match m = Regex.Match(json, "\"lang\"\\s*:\\s*\"([a-z]{2})\"", RegexOptions.IgnoreCase);
                    if (m.Success && I18n.ContainsKey(m.Groups[1].Value))
                        return m.Groups[1].Value.ToLowerInvariant();
                }
            }
            catch { }

            string two = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.ToLowerInvariant();
            return I18n.ContainsKey(two) ? two : "pl";
        }

        [STAThread]
        private static int Main(string[] args)
        {
            try { SetProcessDPIAware(); } catch { }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool silent = false;
            bool noRegistry = false;
            foreach (string raw in args)
            {
                string a = (raw ?? "").Trim();
                if (a.Equals("/S", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/SILENT", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/VERYSILENT", StringComparison.OrdinalIgnoreCase) ||
                    a.Equals("/QUIET", StringComparison.OrdinalIgnoreCase))
                {
                    silent = true;
                }
                else if (a.Equals("/NO-REGISTRY", StringComparison.OrdinalIgnoreCase))
                {
                    noRegistry = true;
                }
            }

            string exePath = Assembly.GetExecutingAssembly().Location;
            string appDir = Path.GetDirectoryName(exePath) ?? AppDomain.CurrentDomain.BaseDirectory;
            string lang = DetectLanguage(appDir);
            Dictionary<string, string> tr = I18n[lang];

            string fullAppDir = Path.GetFullPath(appDir);
            foreach (Process p in Process.GetProcessesByName("AC_AIOCR_Book_Reader"))
            {
                try
                {
                    string pFile = (p.MainModule != null) ? p.MainModule.FileName : "";
                    if (!string.IsNullOrEmpty(pFile) && !pFile.StartsWith(fullAppDir, StringComparison.OrdinalIgnoreCase))
                        continue;
                    if (!silent)
                    {
                        MessageBox.Show(tr["running"], tr["title"], MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        return 2;
                    }
                    p.Kill();
                    p.WaitForExit(3000);
                }
                catch { }
            }

            if (!silent)
            {
                DialogResult ans = MessageBox.Show(tr["ask"], tr["title"], MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (ans != DialogResult.Yes)
                    return 0;
            }

            RemoveShortcuts(appDir);
            if (!noRegistry)
            {
                try { Registry.CurrentUser.DeleteSubKeyTree(RegistryKeyPath, false); } catch { }
            }

            RemoveProgramFiles(appDir, exePath);

            if (!silent)
            {
                MessageBox.Show(tr["done"], tr["title"], MessageBoxButtons.OK, MessageBoxIcon.Information);
            }

            ScheduleSelfDelete(exePath, appDir);
            return 0;
        }

        private static void RemoveShortcuts(string appDir)
        {
            string manifestPath = Path.Combine(appDir, "install_manifest.txt");
            if (File.Exists(manifestPath))
            {
                try
                {
                    foreach (string line in File.ReadAllLines(manifestPath, Encoding.UTF8))
                    {
                        if (line.StartsWith("SHORTCUT:", StringComparison.Ordinal))
                        {
                            string lnk = line.Substring("SHORTCUT:".Length).Trim();
                            if (lnk.EndsWith(".lnk", StringComparison.OrdinalIgnoreCase) && File.Exists(lnk))
                            {
                                try { File.Delete(lnk); } catch { }
                                try
                                {
                                    string parent = Path.GetDirectoryName(lnk);
                                    if (!string.IsNullOrEmpty(parent) &&
                                        Path.GetFileName(parent).Equals("AC AIOCR Book Reader", StringComparison.OrdinalIgnoreCase) &&
                                        Directory.Exists(parent) &&
                                        Directory.GetFileSystemEntries(parent).Length == 0)
                                    {
                                        Directory.Delete(parent, false);
                                    }
                                }
                                catch { }
                            }
                        }
                    }
                }
                catch { }
            }
        }

        private static void RemoveProgramFiles(string appDir, string selfExe)
        {
            string[] knownSubdirs = { "silnik2", "tessdata", "lang", "_cache", "logs", "__pycache__" };
            foreach (string sub in knownSubdirs)
            {
                string full = Path.Combine(appDir, sub);
                if (Directory.Exists(full))
                {
                    try { Directory.Delete(full, true); } catch { }
                }
            }

            string wyniki = Path.Combine(appDir, "Wyniki");
            if (Directory.Exists(wyniki))
            {
                try
                {
                    if (Directory.GetFileSystemEntries(wyniki).Length == 0)
                        Directory.Delete(wyniki, false);
                }
                catch { }
            }

            try
            {
                foreach (string file in Directory.GetFiles(appDir))
                {
                    if (string.Equals(Path.GetFullPath(file), Path.GetFullPath(selfExe), StringComparison.OrdinalIgnoreCase))
                        continue;
                    try { File.Delete(file); } catch { }
                }
            }
            catch { }
        }

        private static void ScheduleSelfDelete(string selfExe, string appDir)
        {
            try
            {
                string cmdArgs = string.Format(
                    "/C ping 127.0.0.1 -n 2 > nul & del /F /Q \"{0}\" > nul 2>&1 & rmdir \"{1}\" > nul 2>&1",
                    selfExe,
                    appDir
                );
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", cmdArgs)
                {
                    WindowStyle = ProcessWindowStyle.Hidden,
                    CreateNoWindow = true,
                    UseShellExecute = false
                };
                Process.Start(psi);
            }
            catch { }
        }
    }
}
