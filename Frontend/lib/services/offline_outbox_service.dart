import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

/// Offline-first outbox for validated farmer observations (harvests, costs, soil
/// cards). Keeps zero idle CPU usage and prevents duplicate submissions on flaky
/// rural 2G/3G networks via UUID idempotency keys.
class OutboxItem {
  final String id;
  final String kind; // e.g. 'harvest', 'cost', 'soil_card'
  final Map<String, dynamic> payload;
  final String createdAt;
  final int attempts;
  final String status; // 'PENDING' | 'QUARANTINED'
  final String? lastError;

  const OutboxItem({
    required this.id,
    required this.kind,
    required this.payload,
    required this.createdAt,
    this.attempts = 0,
    this.status = 'PENDING',
    this.lastError,
  });

  Map<String, dynamic> toJson() => {
        'id': id,
        'kind': kind,
        'payload': payload,
        'created_at': createdAt,
        'attempts': attempts,
        'status': status,
        if (lastError != null) 'last_error': lastError,
      };

  factory OutboxItem.fromJson(Map<String, dynamic> json) => OutboxItem(
        id: (json['id'] ?? '').toString(),
        kind: (json['kind'] ?? '').toString(),
        payload: Map<String, dynamic>.from(json['payload'] as Map? ?? const {}),
        createdAt: (json['created_at'] ?? '').toString(),
        attempts: (json['attempts'] as num?)?.toInt() ?? 0,
        status: (json['status'] ?? 'PENDING').toString(),
        lastError: json['last_error']?.toString(),
      );

  OutboxItem copyWith({int? attempts, String? status, String? lastError}) =>
      OutboxItem(
        id: id,
        kind: kind,
        payload: payload,
        createdAt: createdAt,
        attempts: attempts ?? this.attempts,
        status: status ?? this.status,
        lastError: lastError ?? this.lastError,
      );
}

enum OutboxSendResult { accepted, retryLater, rejected }

class OutboxFlushSummary {
  final int sent;
  final int pending;
  final int quarantined;

  const OutboxFlushSummary({
    required this.sent,
    required this.pending,
    required this.quarantined,
  });
}

class OfflineOutboxService {
  static const _storageKey = 'agrykey_offline_outbox_v1';
  static const int maxItems = 200;
  static const int maxAttempts = 5;
  static final _uuid = Uuid();

  Future<List<OutboxItem>> loadAll() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_storageKey);
    if (raw == null || raw.isEmpty) return const [];
    try {
      final list = jsonDecode(raw) as List<dynamic>;
      return list
          .whereType<Map>()
          .map((e) => OutboxItem.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (_) {
      return const [];
    }
  }

  Future<void> _saveAll(List<OutboxItem> items) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      _storageKey,
      jsonEncode(items.map((e) => e.toJson()).toList()),
    );
  }

  Future<OutboxItem> enqueue({
    required String kind,
    required Map<String, dynamic> payload,
  }) async {
    final items = List<OutboxItem>.from(await loadAll());
    if (items.length >= maxItems) {
      throw StateError('Offline queue is full. Connect to sync saved entries.');
    }
    final item = OutboxItem(
      id: _uuid.v4(),
      kind: kind,
      payload: payload,
      createdAt: DateTime.now().toUtc().toIso8601String(),
    );
    items.add(item);
    await _saveAll(items);
    return item;
  }

  /// Flush pending items sequentially using a caller-supplied uploader.
  /// Accepted items are removed; rejected items (e.g. validation error) are
  /// quarantined with a visible reason rather than silently dropped.
  Future<OutboxFlushSummary> flush(
    Future<OutboxSendResult> Function(OutboxItem item) send,
  ) async {
    final items = await loadAll();
    final remaining = <OutboxItem>[];
    var sent = 0;
    var quarantined = 0;

    for (final item in items) {
      if (item.status == 'QUARANTINED') {
        remaining.add(item);
        quarantined++;
        continue;
      }
      final result = await send(item);
      switch (result) {
        case OutboxSendResult.accepted:
          sent++;
        case OutboxSendResult.rejected:
          remaining.add(item.copyWith(
            attempts: item.attempts + 1,
            status: 'QUARANTINED',
            lastError: 'Rejected by server validation; review and resubmit.',
          ));
          quarantined++;
        case OutboxSendResult.retryLater:
          final nextAttempts = item.attempts + 1;
          if (nextAttempts >= maxAttempts) {
            remaining.add(item.copyWith(
              attempts: nextAttempts,
              status: 'QUARANTINED',
              lastError: 'Could not sync after $maxAttempts attempts.',
            ));
            quarantined++;
          } else {
            remaining.add(item.copyWith(attempts: nextAttempts));
          }
      }
    }

    await _saveAll(remaining);
    return OutboxFlushSummary(
      sent: sent,
      pending: remaining.length - quarantined,
      quarantined: quarantined,
    );
  }
}
