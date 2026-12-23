import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/api_config.dart';

/// Lightweight, crash-safe offline Knowledge Pack client designed for 3 GB RAM
/// phones (zero background polling, atomic SHA-256 swap, fast-network gated).
class EdgeKnowledgePack {
  final String state;
  final String packVersion;
  final String generatedAt;
  final String dataQuality;
  final String sha256;
  final List<Map<String, dynamic>> districtPricePriors;
  final List<Map<String, dynamic>> schemesSummary;
  final Map<String, Map<String, String>> navigationSynonyms;

  const EdgeKnowledgePack({
    required this.state,
    required this.packVersion,
    required this.generatedAt,
    required this.dataQuality,
    required this.sha256,
    required this.districtPricePriors,
    required this.schemesSummary,
    required this.navigationSynonyms,
  });

  factory EdgeKnowledgePack.fromJson(Map<String, dynamic> json) {
    final region = json['region'] as Map<String, dynamic>? ?? const {};
    final content = json['content'] as Map<String, dynamic>? ?? const {};
    final rawPriors = content['district_price_priors'] as List<dynamic>? ?? const [];
    final rawSchemes = content['schemes_summary'] as List<dynamic>? ?? const [];
    final rawNav = content['navigation_synonyms'] as Map<String, dynamic>? ?? const {};

    final nav = <String, Map<String, String>>{};
    rawNav.forEach((lang, value) {
      if (value is Map) {
        nav[lang] = value.map(
          (k, v) => MapEntry(k.toString(), v.toString()),
        );
      }
    });

    return EdgeKnowledgePack(
      state: (region['state'] ?? '').toString(),
      packVersion: (json['pack_version'] ?? '').toString(),
      generatedAt: (json['generated_at'] ?? '').toString(),
      dataQuality: (json['data_quality'] ?? 'EMPTY_REFERENCE').toString(),
      sha256: (json['sha256'] ?? '').toString(),
      districtPricePriors: rawPriors
          .whereType<Map>()
          .map((e) => Map<String, dynamic>.from(e))
          .toList(),
      schemesSummary: rawSchemes
          .whereType<Map>()
          .map((e) => Map<String, dynamic>.from(e))
          .toList(),
      navigationSynonyms: nav,
    );
  }
}

enum KnowledgeSyncStatus {
  skippedGateClosed,
  skippedThrottled,
  alreadyCurrent,
  updated,
  rejectedHashMismatch,
  failed,
}

class EdgeKnowledgeService {
  final http.Client _client;
  final Future<Directory> Function() _directoryProvider;
  final DateTime Function() _now;
  final String _baseUrl;

  EdgeKnowledgeService({
    http.Client? client,
    Future<Directory> Function()? directoryProvider,
    DateTime Function()? now,
    String? baseUrl,
  })  : _client = client ?? http.Client(),
        _directoryProvider = directoryProvider ?? getApplicationDocumentsDirectory,
        _now = now ?? DateTime.now,
        _baseUrl = baseUrl ?? ApiConfig.baseUrl;

  static String _safeKey(String state) =>
      state.trim().toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '_');

  static dynamic _canonicalize(dynamic value) {
    if (value is Map) {
      final sortedKeys = value.keys.map((k) => k.toString()).toList()..sort();
      return {
        for (final k in sortedKeys) k: _canonicalize(value[k]),
      };
    }
    if (value is List) {
      return value.map(_canonicalize).toList();
    }
    return value;
  }

  /// Compute SHA-256 hex digest matching backend `compute_pack_sha256()`.
  static String computeCanonicalSha256(Map<String, dynamic> pack) {
    final copy = Map<String, dynamic>.from(pack)..remove('sha256');
    final encoded = jsonEncode(_canonicalize(copy));
    return sha256.convert(utf8.encode(encoded)).toString();
  }

  Future<File> _packFile(String state, {bool tmp = false}) async {
    final dir = await _directoryProvider();
    final safe = _safeKey(state);
    return File('${dir.path}/agrykey_pack_$safe${tmp ? '.tmp' : '.json'}');
  }

  Future<EdgeKnowledgePack?> loadLocalPack(String state) async {
    try {
      final file = await _packFile(state).timeout(const Duration(milliseconds: 500));
      if (!await file.exists()) return null;
      final decoded = jsonDecode(await file.readAsString());
      if (decoded is! Map<String, dynamic>) return null;
      final expectedHash = (decoded['sha256'] ?? '').toString();
      if (expectedHash.isEmpty || computeCanonicalSha256(decoded) != expectedHash) {
        return null;
      }
      return EdgeKnowledgePack.fromJson(decoded);
    } catch (_) {
      return null;
    }
  }

  /// Sync only when explicitly allowed (fast network/Wi-Fi + battery > 20%).
  /// Never overwrites a valid active pack with corrupted or partial data.
  Future<KnowledgeSyncStatus> syncIfAllowed(
    String state, {
    required bool fastNetworkAllowed,
    bool force = false,
    Duration minInterval = const Duration(hours: 24),
  }) async {
    if (!fastNetworkAllowed) return KnowledgeSyncStatus.skippedGateClosed;

    final safe = _safeKey(state);
    final prefs = await SharedPreferences.getInstance();
    final lastKey = 'kp_last_sync_$safe';
    if (!force) {
      final lastMs = prefs.getInt(lastKey);
      if (lastMs != null) {
        final elapsed = _now().difference(DateTime.fromMillisecondsSinceEpoch(lastMs));
        if (elapsed < minInterval) return KnowledgeSyncStatus.skippedThrottled;
      }
    }

    final encodedState = Uri.encodeComponent(state.trim());
    try {
      final manifestResp = await _client
          .get(Uri.parse('$_baseUrl/api/v1/knowledge-pack/$encodedState/manifest'))
          .timeout(const Duration(seconds: 8));
      if (manifestResp.statusCode != 200) return KnowledgeSyncStatus.failed;
      final manifest = jsonDecode(utf8.decode(manifestResp.bodyBytes)) as Map<String, dynamic>;
      final remoteVersion = (manifest['pack_version'] ?? '').toString();
      final remoteHash = (manifest['sha256'] ?? '').toString();

      final current = await loadLocalPack(state);
      if (current != null &&
          current.packVersion == remoteVersion &&
          current.sha256 == remoteHash) {
        await prefs.setInt(lastKey, _now().millisecondsSinceEpoch);
        return KnowledgeSyncStatus.alreadyCurrent;
      }

      final packResp = await _client
          .get(Uri.parse('$_baseUrl/api/v1/knowledge-pack/$encodedState'))
          .timeout(const Duration(seconds: 15));
      if (packResp.statusCode != 200) return KnowledgeSyncStatus.failed;

      final decoded = jsonDecode(utf8.decode(packResp.bodyBytes));
      if (decoded is! Map<String, dynamic>) return KnowledgeSyncStatus.failed;

      final actualHash = computeCanonicalSha256(decoded);
      final declaredHash = (decoded['sha256'] ?? '').toString();
      if (actualHash != remoteHash || actualHash != declaredHash) {
        return KnowledgeSyncStatus.rejectedHashMismatch;
      }

      final tmpFile = await _packFile(state, tmp: true);
      final activeFile = await _packFile(state);
      await tmpFile.writeAsString(jsonEncode(decoded), flush: true);
      await tmpFile.rename(activeFile.path);
      await prefs.setInt(lastKey, _now().millisecondsSinceEpoch);
      return KnowledgeSyncStatus.updated;
    } catch (_) {
      final tmpFile = await _packFile(state, tmp: true);
      if (await tmpFile.exists()) {
        await tmpFile.delete();
      }
      return KnowledgeSyncStatus.failed;
    }
  }
}
