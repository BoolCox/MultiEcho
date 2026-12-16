using System.Text.RegularExpressions;
using Microsoft.Extensions.Hosting;

namespace Launcher.Services;

internal sealed partial class LauncherHostedService(
    NapCatManager napcat,
    NonebotManager nonebot,
    LogService log) : BackgroundService
{
    private static readonly Regex s_napcatFolderRegex = FolderRegex();

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var currentDir = Directory.GetCurrentDirectory();
        var nonebotDir = Path.Combine(currentDir, "nonebot");
        var napcatDirs = Directory.GetDirectories(currentDir)
            .Where(d => s_napcatFolderRegex.IsMatch(Path.GetFileName(d)))
            .Order()
            .ToArray();

        if (napcatDirs.Length == 0)
        {
            log.Write("app", "未找到 NapCat 文件夹 (napcat1, napcat2, ...)");
        }
        else
        {
            log.Write("app", $"找到 {napcatDirs.Length} NapCat 实例");
            foreach (var dir in napcatDirs)
            {
                log.Write("app", $" - {Path.GetFileName(dir)}");
            }

            LinkConfigs(napcatDirs, log);
            PatchNapCats(napcatDirs);
            log.Write("app", "启动中...");
            nonebot.Start(nonebotDir);

            // 后台逐个错峰启动，不阻塞浏览器打开循环
            _ = LaunchNapCatsAsync(napcatDirs, stoppingToken);
        }

        while (!stoppingToken.IsCancellationRequested)
        {
            napcat.OpenPendingBrowsers();

            try
            {
                await Task.Delay(1000, stoppingToken);
            }
            catch (OperationCanceledException)
            {
                break;
            }
        }
    }

    private async Task LaunchNapCatsAsync(string[] dirs, CancellationToken stoppingToken)
    {
        try
        {
            await napcat.LaunchAllAsync(dirs, stoppingToken);
        }
        catch (OperationCanceledException)
        {
        }
        catch (Exception ex)
        {
            log.Write("app", $"NapCat 启动异常: {ex.Message}");
        }
    }

    private static void LinkConfigs(string[] dirs, LogService log)
    {
        var primary = Path.Combine(dirs[0], "config");
        foreach (var dir in dirs.Skip(1))
        {
            var link = Path.Combine(dir, "config");
            var name = Path.GetFileName(dir);
            try
            {
                if (Directory.Exists(link) || File.Exists(link))
                {
                    if ((File.GetAttributes(link) & FileAttributes.ReparsePoint) != 0)
                        continue;
                    Directory.Delete(link, true);
                }

                Directory.CreateSymbolicLink(link, primary);
                log.Write("app", $"[{name}] config linked to {primary}");
            }
            catch (Exception ex)
            {
                log.Write("app", $"[{name}] config link failed: {ex.Message}");
            }
        }
    }

    private static void PatchNapCats(string[] dirs)
    {
        foreach (var dir in dirs)
        {
            var file = Path.Combine(dir, "napcat.mjs");
            var content = File.ReadAllText(file);
            var patched = AppMetricsLoopRegex().Replace(content, """$0${m}.serviceName !== "node.mojom.NodeService" || """);
            if (patched != content)
                File.WriteAllText(file, patched);
        }
    }

    [GeneratedRegex("^napcat\\d+$", RegexOptions.IgnoreCase | RegexOptions.Compiled, "zh-CN")]
    private static partial Regex FolderRegex();

    [GeneratedRegex(@"for\s*\(const (?<m>\w+) of \w+\)\s*\{\s*const (?<p>\w+)\s*=\s*\k<m>\.pid;\s*if\s*\(!\((?=\k<p>\s*===)")]
    private static partial Regex AppMetricsLoopRegex();
}
