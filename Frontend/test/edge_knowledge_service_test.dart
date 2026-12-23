import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:agrikey/services/edge_knowledge_service.dart';
import 'package:agrikey/services/offline_outbox_service.dart';

Map<String, dynamic> _samplePack(String version, {double price = 2500}) {
  final pack = <String, dynamic>{
    'schema_version': 1,
    'pack_version': version,
    'region': {
      'state': 'Kerala',
      'districts': ['Palakkad']
    },
    'generated_at': '2026-12-23T12:00:00+00:00',
    'data_quality': 'VERIFIED_REFERENCE',
    'content': {
      'district_price_priors': [
        {
          'district': 'Palakkad',
          'crop': 'Amaranthus',
          'modal_price': price,
          'unit': 'quintal',
          'is_live': false,
        }
      ],
      'schemes_summary': [],
      'navigation_synonyms': {
        'ml': {'വില': 'openMarket'}
      },
    },
  };
  pack['sha256'] = EdgeKnowledgeService.computeCanonicalSha256(pack);
  return pack;
}

void main() {
  late Directory tempDir;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    tempDir = await Directory.systemTemp.createTemp('agrykey_edge_test_');
  });

  tearDown(() async {
    if (await tempDir.exists()) {
      await tempDir.delete(recursive: true);
    }
  });

  test('skips download when fast network gate is closed', () async {
    var requests = 0;
    final service = EdgeKnowledgeService(
      client: MockClient((_) async {
        requests++;
        return http.Response('{}', 200);
      }),
      directoryProvider: () async => tempDir,
      baseUrl: 'https://example.test',
    );

    final status = await service.syncIfAllowed(
      'Kerala',
      fastNetworkAllowed: false,
    );
    expect(status, KnowledgeSyncStatus.skippedGateClosed);
    expect(requests, 0);
  });

  test('downloads, verifies SHA-256, and skips unchanged manifest', () async {
    final pack = _samplePack('2026.12.23.abc123');
    final client = MockClient((req) async {
      if (req.url.path.endsWith('/manifest')) {
        return http.Response(
          jsonEncode({
            'state': 'Kerala',
            'pack_version': pack['pack_version'],
            'sha256': pack['sha256'],
            'size_bytes': utf8.encode(jsonEncode(pack)).length,
          }),
          200,
        );
      }
      return http.Response.bytes(
        utf8.encode(jsonEncode(pack)),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      );
    });

    final service = EdgeKnowledgeService(
      client: client,
      directoryProvider: () async => tempDir,
      baseUrl: 'https://example.test',
    );

    expect(
      await service.syncIfAllowed('Kerala', fastNetworkAllowed: true),
      KnowledgeSyncStatus.updated,
    );
    final loaded = await service.loadLocalPack('Kerala');
    expect(loaded, isNotNull);
    expect(loaded!.packVersion, '2026.12.23.abc123');
    expect(loaded.districtPricePriors.first['is_live'], isFalse);

    expect(
      await service.syncIfAllowed('Kerala',
          fastNetworkAllowed: true, force: true),
      KnowledgeSyncStatus.alreadyCurrent,
    );
  });

  test('rejects corrupted SHA-256 and keeps previous valid pack intact',
      () async {
    final good = _samplePack('v1', price: 2500);
    final bad = _samplePack('v2', price: 9999);
    var serveCorrupted = false;

    final client = MockClient((req) async {
      if (req.url.path.endsWith('/manifest')) {
        final target = serveCorrupted ? bad : good;
        return http.Response(
          jsonEncode({
            'state': 'Kerala',
            'pack_version': target['pack_version'],
            'sha256': target['sha256'],
            'size_bytes': utf8.encode(jsonEncode(target)).length,
          }),
          200,
        );
      }
      if (serveCorrupted) {
        final tampered = Map<String, dynamic>.from(bad);
        tampered['content'] = {
          'district_price_priors': [
            {'crop': 'Tampered', 'modal_price': 1}
          ]
        };
        return http.Response.bytes(
          utf8.encode(jsonEncode(tampered)),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }
      return http.Response.bytes(
        utf8.encode(jsonEncode(good)),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      );
    });

    final service = EdgeKnowledgeService(
      client: client,
      directoryProvider: () async => tempDir,
      baseUrl: 'https://example.test',
    );

    expect(
      await service.syncIfAllowed('Kerala', fastNetworkAllowed: true),
      KnowledgeSyncStatus.updated,
    );

    serveCorrupted = true;
    expect(
      await service.syncIfAllowed('Kerala',
          fastNetworkAllowed: true, force: true),
      KnowledgeSyncStatus.rejectedHashMismatch,
    );

    final stillGood = await service.loadLocalPack('Kerala');
    expect(stillGood!.packVersion, 'v1');
    expect(stillGood.districtPricePriors.first['modal_price'], 2500);
  });

  test('offline outbox accepts, retries, and quarantines rejected entries',
      () async {
    final outbox = OfflineOutboxService();
    final a = await outbox.enqueue(kind: 'harvest', payload: {'kg': 100});
    final b = await outbox.enqueue(kind: 'cost', payload: {'inr': -5});
    final c = await outbox.enqueue(kind: 'soil_card', payload: {'ph': 5.8});

    final summary = await outbox.flush((item) async {
      if (item.id == a.id) return OutboxSendResult.accepted;
      if (item.id == b.id) return OutboxSendResult.rejected;
      if (item.id == c.id) return OutboxSendResult.retryLater;
      return OutboxSendResult.retryLater;
    });

    expect(summary.sent, 1);
    expect(summary.quarantined, 1);
    expect(summary.pending, 1);

    final remaining = await outbox.loadAll();
    expect(remaining.length, 2);
    expect(remaining.firstWhere((e) => e.id == b.id).status, 'QUARANTINED');
    expect(remaining.firstWhere((e) => e.id == c.id).attempts, 1);
  });
}
