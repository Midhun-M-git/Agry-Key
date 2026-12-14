import 'dart:convert';
import 'package:latlong2/latlong.dart';
import 'package:shared_preferences/shared_preferences.dart';

class FarmBoundaryDraft {
  final String draftKey;
  final int? plotId;
  final String plotName;
  final String soilType;
  final String waterSource;
  final String measurementMethod;
  final List<LatLng> vertices;
  final bool isPolygonClosed;
  final bool pendingSync;
  final Map<String, dynamic>? gpsAccuracyMetadata;
  final DateTime updatedAt;

  const FarmBoundaryDraft({
    required this.draftKey,
    this.plotId,
    required this.plotName,
    this.soilType = '',
    this.waterSource = '',
    required this.measurementMethod,
    required this.vertices,
    this.isPolygonClosed = false,
    this.pendingSync = false,
    this.gpsAccuracyMetadata,
    required this.updatedAt,
  });

  Map<String, dynamic> toJson() {
    return {
      'draft_key': draftKey,
      if (plotId != null) 'plot_id': plotId,
      'plot_name': plotName,
      'soil_type': soilType,
      'water_source': waterSource,
      'measurement_method': measurementMethod,
      'vertices': vertices
          .map((v) => {'lat': v.latitude, 'lon': v.longitude})
          .toList(),
      'is_polygon_closed': isPolygonClosed,
      'pending_sync': pendingSync,
      if (gpsAccuracyMetadata != null)
        'gps_accuracy_metadata': gpsAccuracyMetadata,
      'updated_at': updatedAt.toIso8601String(),
    };
  }

  factory FarmBoundaryDraft.fromJson(Map<String, dynamic> json) {
    final rawVerts = json['vertices'] as List<dynamic>? ?? const [];
    final pts = <LatLng>[];
    for (final item in rawVerts) {
      if (item is Map) {
        final lat = (item['lat'] as num?)?.toDouble();
        final lon = (item['lon'] as num?)?.toDouble();
        if (lat != null && lon != null) {
          pts.add(LatLng(lat, lon));
        }
      }
    }
    return FarmBoundaryDraft(
      draftKey: json['draft_key'] as String? ?? 'default',
      plotId: (json['plot_id'] as num?)?.toInt(),
      plotName: json['plot_name'] as String? ?? 'Main Plot',
      soilType: json['soil_type'] as String? ?? '',
      waterSource: json['water_source'] as String? ?? '',
      measurementMethod: json['measurement_method'] as String? ?? 'MANUAL_MAP',
      vertices: pts,
      isPolygonClosed: json['is_polygon_closed'] as bool? ?? false,
      pendingSync: json['pending_sync'] as bool? ?? false,
      gpsAccuracyMetadata: json['gps_accuracy_metadata'] is Map<String, dynamic>
          ? Map<String, dynamic>.from(json['gps_accuracy_metadata'] as Map)
          : null,
      updatedAt: DateTime.tryParse(json['updated_at']?.toString() ?? '') ??
          DateTime.now().toUtc(),
    );
  }
}

/// Persists unsaved farmland boundary drafts in SharedPreferences without auth secrets.
class FarmMapDraftService {
  const FarmMapDraftService._();

  static const String _prefPrefix = 'agrykey_farm_boundary_draft_v1_';

  static String buildDraftKey({int? plotId, String? plotName}) {
    if (plotId != null && plotId > 0) return 'plot_$plotId';
    final norm = (plotName ?? 'main_plot')
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'[^a-z0-9]+'), '_');
    return 'name_${norm.isEmpty ? 'main_plot' : norm}';
  }

  static Future<void> saveDraft(FarmBoundaryDraft draft) async {
    final prefs = await SharedPreferences.getInstance();
    final written = await prefs.setString(
      '$_prefPrefix${draft.draftKey}',
      jsonEncode(draft.toJson()),
    );
    if (!written) throw StateError('Failed to store boundary draft');
  }

  static Future<FarmBoundaryDraft?> loadDraft(String draftKey) async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString('$_prefPrefix$draftKey');
    if (raw == null || raw.isEmpty) return null;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic>) {
        return FarmBoundaryDraft.fromJson(decoded);
      }
    } catch (_) {}
    return null;
  }

  static Future<void> deleteDraft(String draftKey) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('$_prefPrefix$draftKey');
  }
}
