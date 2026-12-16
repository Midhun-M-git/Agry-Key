import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import 'package:url_launcher/url_launcher.dart';
import '../core/api_config.dart';
import '../widgets/update_dialog.dart';
import '../utils/http_json.dart';

class UpdateInfo {
  final bool hasUpdate;
  final String latestVersion;
  final String currentVersion;
  final String title;
  final String notes;
  final String downloadUrl;

  const UpdateInfo({
    required this.hasUpdate,
    required this.latestVersion,
    required this.currentVersion,
    required this.title,
    required this.notes,
    required this.downloadUrl,
  });
}

class UpdateService {
  /// Compares two version strings (e.g. "v1.0.10" vs "v1.0.9").
  /// Returns true if latest > current.
  static bool isNewerVersion(String latestRaw, String currentRaw) {
    try {
      // If current is default placeholder, always treat any real release as newer
      final cleanCurrent = currentRaw.toLowerCase().replaceAll('v', '').trim();
      if (cleanCurrent == '1.0.0' || cleanCurrent == '0.0.0') {
        // Any tag from GitHub is newer than our default placeholder
        final latestParts = _parseVersion(latestRaw);
        return latestParts.isNotEmpty && latestParts.any((p) => p > 0);
      }

      final latestParts = _parseVersion(latestRaw);
      final currentParts = _parseVersion(currentRaw);

      final maxLen = latestParts.length > currentParts.length
          ? latestParts.length
          : currentParts.length;

      for (int i = 0; i < maxLen; i++) {
        final l = i < latestParts.length ? latestParts[i] : 0;
        final c = i < currentParts.length ? currentParts[i] : 0;
        if (l > c) return true;
        if (l < c) return false;
      }
      return false;
    } catch (_) {
      return latestRaw.trim() != currentRaw.trim();
    }
  }

  static List<int> _parseVersion(String v) {
    final cleaned = v.toLowerCase().replaceAll('v', '').trim();
    final parts = cleaned.split(RegExp(r'[\.\+\-_]'));
    final nums = <int>[];
    for (final p in parts) {
      final n = int.tryParse(p.replaceAll(RegExp(r'\D'), ''));
      if (n != null) nums.add(n);
    }
    return nums.isNotEmpty ? nums : [0];
  }

  /// Reads release version and APK from the same published GitHub release.
  static Future<UpdateInfo?> checkUpdate() async {
    // In Google Play Store builds, direct APK download/self-updating is disabled
    if (ApiConfig.isPlayStore) {
      return null;
    }

    final currentVersion = ApiConfig.appVersion;

    String? redirectLatestTag;
    // 1. Direct GitHub redirect check (Zero rate limits, instantaneous)
    try {
      final client = http.Client();
      final request = http.Request(
        'GET',
        Uri.parse('https://github.com/Midhun-M-git/Agry-Key/releases/latest'),
      )..followRedirects = false;
      final streamed =
          await client.send(request).timeout(const Duration(seconds: 4));
      final location = streamed.headers['location'];
      if (location != null && location.contains('/releases/tag/')) {
        redirectLatestTag = location.split('/releases/tag/').last.trim();
      }
    } catch (_) {}

    // 2. Try Backend Proxy
    Map<String, dynamic>? backendData;
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/services/app-update');
      final res = await http.get(uri).timeout(const Duration(seconds: 4));
      if (res.statusCode == 200) {
        backendData = decodeJsonUtf8(res) as Map<String, dynamic>;
      }
    } catch (_) {}

    // Read the release asset from GitHub so a stale API cache cannot combine
    // a new version tag with an APK from an older release.
    Map<String, dynamic>? releaseData;
    try {
      final response = await http.get(
        Uri.parse(
            'https://api.github.com/repos/Midhun-M-git/Agry-Key/releases/latest'),
        headers: {
          'Accept': 'application/vnd.github+json',
          'Cache-Control': 'no-cache',
        },
      ).timeout(const Duration(seconds: 8));
      if (response.statusCode == 200) {
        final decoded = decodeJsonUtf8(response);
        if (decoded is Map<String, dynamic> &&
            decoded['draft'] != true &&
            decoded['prerelease'] != true) {
          releaseData = decoded;
        }
      }
    } catch (_) {}

    final githubTag = releaseData?['tag_name'] as String?;
    var latest = githubTag != null &&
            (redirectLatestTag == null ||
                !isNewerVersion(redirectLatestTag, githubTag))
        ? githubTag
        : redirectLatestTag ?? '';
    if (latest.isEmpty) {
      try {
        final ghUri = Uri.parse(
            'https://api.github.com/repos/Midhun-M-git/Agry-Key/releases/latest');
        final res = await http.get(
          ghUri,
          headers: {'Accept': 'application/vnd.github.v3+json'},
        ).timeout(const Duration(seconds: 4));

        if (res.statusCode == 200) {
          final data = decodeJsonUtf8(res) as Map<String, dynamic>;
          final ghTag = (data['tag_name'] as String? ?? '').trim();
          if (isNewerVersion(ghTag, latest)) {
            latest = ghTag;
          }
        }
      } catch (_) {}
    }

    if (latest.isNotEmpty) {
      final hasUpdate = isNewerVersion(latest, currentVersion);
      String? downloadUrl = _githubApkForTag(releaseData, latest);
      if (downloadUrl == null && backendData?['latest_version'] == latest) {
        downloadUrl = backendData?['download_url'] as String?;
      }
      if (downloadUrl == null ||
          downloadUrl.trim().isEmpty ||
          !downloadUrl.toLowerCase().split('?').first.endsWith('.apk')) {
        return null;
      }
      final releaseMatches = releaseData?['tag_name'] == latest;
      final backendMatches = backendData?['latest_version'] == latest;
      final title = releaseMatches
          ? releaseData!['name'] as String? ?? 'AgriKey Release $latest'
          : backendMatches
              ? backendData!['release_title'] as String? ??
                  'AgriKey Release $latest'
              : 'AgriKey Release $latest';
      final notes = releaseMatches
          ? releaseData!['body'] as String? ??
              'No release notes were published.'
          : backendMatches
              ? backendData!['release_notes'] as String? ??
                  'No release notes were published.'
              : 'No release notes were published.';

      return UpdateInfo(
        hasUpdate: hasUpdate,
        latestVersion: latest,
        currentVersion: currentVersion,
        title: title,
        notes: notes,
        downloadUrl: downloadUrl,
      );
    }

    return null;
  }

  static String? _githubApkForTag(Map<String, dynamic>? release, String tag) {
    if (release?['tag_name'] != tag || release?['assets'] is! List) return null;
    final assets = (release!['assets'] as List).whereType<Map>();
    final urls = <String, String>{};
    for (final asset in assets) {
      final name = asset['name'];
      final url = asset['browser_download_url'];
      if (name is String && url is String) urls[name] = url;
    }
    return urls['agrikey-$tag.apk'] ??
        urls['agrikey-latest.apk'] ??
        urls['app-release.apk'];
  }

  /// Automatically or manually checks and prompts the user with the update popup.
  static Future<void> checkForUpdate(
    BuildContext context, {
    bool manual = false,
  }) async {
    // Play Store policy: In-app self-updater is disabled
    if (ApiConfig.isPlayStore) return;

    // Keep the release prompt from covering first-run onboarding in debug.
    // A manual check from Settings is still allowed.
    if (kDebugMode && !manual) return;

    if (manual) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text("Checking for updates..."),
            duration: Duration(seconds: 2),
          ),
        );
      }
    }

    final info = await checkUpdate();
    if (!context.mounted) return;

    if (info != null && info.hasUpdate) {
      showDialog(
        context: context,
        barrierDismissible: true,
        builder: (_) => UpdateDialog(info: info),
      );
    } else if (manual) {
      final currentVer = ApiConfig.appVersion;
      final latestVer = info?.latestVersion ?? 'unknown';
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            info == null
                ? "Could not connect to update server. Check your internet connection."
                : "You are already using the latest version ($currentVer) — Latest: $latestVer",
          ),
          backgroundColor:
              info == null ? Colors.orange.shade700 : Colors.green.shade700,
          duration: const Duration(seconds: 4),
        ),
      );
    }
  }

  /// Downloads APK directly inside the app with byte-by-byte progress callback
  /// and automatically triggers the Android Package Installer prompt via OpenFilex.
  static Future<void> downloadAndInstallApk({
    required String downloadUrl,
    required void Function(double progress, int receivedBytes, int totalBytes)
        onProgress,
    required void Function(String error) onError,
  }) async {
    try {
      final client = http.Client();
      final request = http.Request('GET', Uri.parse(downloadUrl))
        ..followRedirects = true
        ..maxRedirects = 5;

      final streamedResponse = await client.send(request);

      if (streamedResponse.statusCode != 200) {
        onError(
            'Failed to download update (HTTP ${streamedResponse.statusCode})');
        return;
      }

      final totalBytes = streamedResponse.contentLength ?? 0;
      final tempDir = await getTemporaryDirectory();
      final apkFile = File('${tempDir.path}/agrikey_update.apk');
      if (await apkFile.exists()) {
        await apkFile.delete();
      }

      final sink = apkFile.openWrite();
      int receivedBytes = 0;

      await for (final chunk in streamedResponse.stream) {
        sink.add(chunk);
        receivedBytes += chunk.length;
        if (totalBytes > 0) {
          onProgress(receivedBytes / totalBytes, receivedBytes, totalBytes);
        } else {
          onProgress(-1.0, receivedBytes, 0);
        }
      }

      await sink.flush();
      await sink.close();

      // Trigger Android Package Installer prompt directly
      final result = await OpenFilex.open(
        apkFile.path,
        type: 'application/vnd.android.package-archive',
      );

      if (result.type != ResultType.done &&
          result.type != ResultType.noAppToOpen) {
        onError(result.message);
      }
    } catch (e) {
      onError('Download error: ${e.toString().replaceAll("Exception: ", "")}');
    }
  }

  /// Launches the APK download URL in phone's browser with on-screen guidance
  static Future<void> launchDownload(BuildContext context, String url) async {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: const Row(
          children: [
            Icon(Icons.downloading_rounded, color: Colors.white),
            SizedBox(width: 12),
            Expanded(
              child: Text(
                "Downloading update... Tap the completed download in your notification bar to install.",
                style: TextStyle(fontWeight: FontWeight.w500),
              ),
            ),
          ],
        ),
        backgroundColor: Colors.green.shade800,
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        duration: const Duration(seconds: 7),
      ),
    );

    final uri = Uri.parse(url);
    try {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    } catch (_) {
      await launchUrl(uri);
    }
  }
}
