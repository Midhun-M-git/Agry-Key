import 'dart:convert';
import 'package:latlong2/latlong.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../utils/farm_geometry.dart';
import 'farm_location.dart';
import 'farm_map_draft_service.dart';

/// One confirmed outline on this device. Its answers never follow a different
/// boundary, a manual comparison or an account.
class GuestPlot {
  static const key = 'confirmed_guest_boundary_v1';
  static const _answers = 'guest_plot_answers_v1';
  final List<LatLng> vertices;
  final double acres;
  final LatLng center;
  final String _revision;
  final String? district;
  final bool? irrigation;
  const GuestPlot._(this.vertices, this.acres, this.center, this._revision,
      this.district, this.irrigation);

  static Future<GuestPlot?> load() async {
    final draft = await FarmMapDraftService.loadDraft(key);
    if (draft == null || !draft.isPolygonClosed || draft.pendingSync) {
      return null;
    }
    final area = FarmGeometry.validateAndMeasure(draft.vertices);
    if (!area.isValid || area.centroid == null) return null;
    final revision = draft.updatedAt.toUtc().toIso8601String();
    String? district;
    bool? water;
    try {
      final prefs = await SharedPreferences.getInstance();
      final data = jsonDecode(prefs.getString(_answers) ?? 'null');
      if (data is Map &&
          data['revision'] == revision &&
          keralaDistricts.contains(data['district'])) {
        district = data['district'] as String;
        final stamp = DateTime.tryParse(data['answered']?.toString() ?? '');
        if (stamp != null) {
          final age = DateTime.now().difference(stamp);
          if (!age.isNegative &&
              age < const Duration(days: 30) &&
              data['water'] is bool) {
            water = data['water'] as bool;
          }
        }
      }
    } catch (_) {/* A missing answer must never invalidate a measured area. */}
    return GuestPlot._(draft.vertices, area.areaAcres, area.centroid!, revision,
        district, water);
  }

  Future<void> remember(String district, {bool? water}) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
        _answers,
        jsonEncode({
          'revision': _revision,
          'district': district,
          if (water != null) ...{
            'water': water,
            'answered': DateTime.now().toUtc().toIso8601String()
          }
        }));
  }
}
