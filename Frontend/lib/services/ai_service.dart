import 'dart:convert';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../models/advisory.dart';
import '../core/app_state.dart';
import '../utils/http_json.dart';

class AIService {
  /// Calls the backend Triple-Autonomous-Agent Advisory Engine (/api/v1/advisory/generate).
  static Future<AdvisoryResponse> generateAdvisory({
    required int farmerProfileId,
    required String state,
    required String district,
    required double latitude,
    required double longitude,
    required Map<String, dynamic> farmPortfolio,
  }) async {
    try {
      final payload = {
        'farmer_profile_id': farmerProfileId,
        'state': state,
        'district': district,
        'latitude': latitude,
        'longitude': longitude,
        'farm_portfolio': farmPortfolio,
      };

      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/generate');
      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(payload),
      ).timeout(const Duration(seconds: 30));

      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        final finalStrategy = data['final_strategy'] as String? ?? '';

        return AdvisoryResponse(
          primaryRecommendation: finalStrategy,
          alternatives: [],
          synergies: [],
          weatherAlert: null,
          auditPassed: finalStrategy.isNotEmpty &&
              !finalStrategy.startsWith('Advisory unavailable'),
          generatedAt: DateTime.now(),
        );
      }
    } catch (_) {}

    return AdvisoryResponse(
      primaryRecommendation:
          'Unable to generate advisory at this time. Please check your internet connection and try again.',
      alternatives: [],
      synergies: [],
      weatherAlert: null,
      auditPassed: false,
      generatedAt: DateTime.now(),
    );
  }

  /// Interactive AI chat — calls the real /advisory/chat endpoint.
  static Future<String> askQuestion({
    required String question,
    String state = '',
    String district = '',
    String language = '',
    double? latitude,
    double? longitude,
  }) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/chat');
      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'question': question,
          'state': state,
          'district': district,
          if (language.isNotEmpty) 'language': language,
          if (latitude != null) 'latitude': latitude,
          if (longitude != null) 'longitude': longitude,
        }),
      ).timeout(const Duration(seconds: 20));

      if (response.statusCode == 200) {
        final answer = jsonDecode(utf8.decode(response.bodyBytes))['answer'];
        if (answer is String && answer.trim().isNotEmpty) return answer.trim();
      }
    } catch (_) {}

    return switch (language) {
      'ml' || 'Malayalam' => 'ഇപ്പോൾ മറുപടി കിട്ടിയില്ല. കുറച്ചു കഴിഞ്ഞ് മൈക്ക് അമർത്തി വീണ്ടും ചോദിക്കൂ.',
      'ta' || 'Tamil' => 'இப்போது பதில் கிடைக்கவில்லை. சிறிது நேரம் கழித்து மீண்டும் கேளுங்கள்.',
      _ => 'I could not get an answer. Please try again in a moment.',
    };
  }

  static Future<String> askFarmVoiceQuery({
    required String question,
    required String language,
  }) {
    final place = AppState.advisoryLocation;
    final hasFix = place.latitude != 0 && place.longitude != 0;
    return askVoiceQuery(
      question: question,
      language: language,
      state: place.state,
      district: place.district,
      latitude: hasFix ? place.latitude : null,
      longitude: hasFix ? place.longitude : null,
    );
  }

  /// Voice assistant query — calls /advisory/voice-query which classifies any
  /// free-form question, grounds it in real mandi/forecast/weather/scheme data,
  /// and returns a spoken-friendly answer in the user's language.
  static Future<String> askVoiceQuery({
    required String question,
    String state = '',
    String district = '',
    String language = '',
    double? latitude,
    double? longitude,
  }) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/voice-query');
      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'question': question,
          'state': state,
          'district': district,
          'language': language,
          if (latitude != null) 'latitude': latitude,
          if (longitude != null) 'longitude': longitude,
        }),
      ).timeout(const Duration(seconds: 30));

      if (response.statusCode == 200) {
        final answer = jsonDecode(utf8.decode(response.bodyBytes))['answer'];
        if (answer is String && answer.trim().isNotEmpty) return answer.trim();
      }
    } catch (_) {}

    // Graceful degradation: fall back to plain chat endpoint
    return askQuestion(
      question: question,
      state: state,
      district: district,
      language: language,
      latitude: latitude,
      longitude: longitude,
    );
  }

  /// Test hook for mocking crop recommendations in widget tests
  static Future<Map<String, dynamic>> Function({
    required String state,
    required String district,
    required double acreage,
    required String soilType,
    required String waterSource,
    double latitude,
    double longitude,
    List<Map<String, dynamic>>? cropCandidates,
  })? mockGetCropRecommendations;

  /// Calls multi-variable financial crop optimization endpoint (/api/v1/advisory/crop-recommendations).
  /// Strictly requires verified user-supplied crop parameters or live database observations.
  static Future<Map<String, dynamic>> getCropRecommendations({
    required String state,
    required String district,
    required double acreage,
    required String soilType,
    required String waterSource,
    double latitude = 0.0,
    double longitude = 0.0,
    List<Map<String, dynamic>>? cropCandidates,
  }) async {
    if (mockGetCropRecommendations != null) {
      return mockGetCropRecommendations!(
        state: state,
        district: district,
        acreage: acreage,
        soilType: soilType,
        waterSource: waterSource,
        latitude: latitude,
        longitude: longitude,
        cropCandidates: cropCandidates,
      );
    }
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/crop-recommendations');
      final payload = <String, dynamic>{
        'state': state,
        'district': district,
        'acreage': acreage > 0 ? acreage : 1.0,
        'soil_type': soilType,
        'water_source': waterSource,
        'latitude': latitude,
        'longitude': longitude,
      };
      if (cropCandidates != null && cropCandidates.isNotEmpty) {
        payload['crop_candidates'] = cropCandidates;
      }

      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(payload),
      ).timeout(const Duration(seconds: 15));

      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        if (data.containsKey('strategies')) {
          return data;
        }
      }
    } catch (_) {}

    // Strict Fail-Closed: Never fabricate crop financials or ROI percentages
    return {
      "status": "unavailable",
      "reason": "Crop financial optimization is currently unavailable. Live observations or user inputs required.",
      "strategies": {},
    };
  }
}
