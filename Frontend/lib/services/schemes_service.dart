import 'package:shared_preferences/shared_preferences.dart';
import 'dart:convert';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../models/scheme.dart';
import '../utils/http_json.dart';

class SchemesService {
  /// Fetches active government schemes with optional state, category, or sector filter.
  /// Strictly fails closed: Never returns fabricated scheme cards.
  static Future<List<GovernmentScheme>> fetchSchemes({
    String? state,
    String? category,
    String? sector,
    void Function(List<GovernmentScheme>)? onCached,
  }) async {
    List<GovernmentScheme> saved = const [];
    try {
      final queryParams = <String, String>{};
      if (state != null && state.isNotEmpty) queryParams['state'] = state;
      if (category != null && category.isNotEmpty)
        queryParams['category'] = category;
      if (sector != null && sector.isNotEmpty) queryParams['sector'] = sector;

      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/schemes').replace(
        queryParameters: queryParams.isNotEmpty ? queryParams : null,
      );

      final prefs = await SharedPreferences.getInstance();
      final key = 'official_schemes_v1_$uri';
      final old = prefs.getString(key);
      if (old != null) {
        try {
          saved = (jsonDecode(old) as List)
              .map((e) => GovernmentScheme.fromJson(e))
              .toList();
          onCached?.call(saved);
        } catch (_) {}
      }
      final response = await http.get(uri).timeout(const Duration(seconds: 6));

      if (response.statusCode == 200) {
        final list = decodeJsonUtf8(response) as List<dynamic>;
        final records = list
            .map((item) =>
                GovernmentScheme.fromJson(item as Map<String, dynamic>))
            .toList();
        await prefs.setString(key, response.body);
        return records;
      }
    } catch (_) {}

    return saved;
  }

  /// Fetches detailed scheme data including full eligibility criteria and application steps.
  static Future<GovernmentScheme?> getSchemeDetail(int schemeId) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/schemes/$schemeId');
      final response = await http.get(uri).timeout(const Duration(seconds: 10));

      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        return GovernmentScheme.fromJson(data);
      }
    } catch (_) {}

    return null;
  }
}
