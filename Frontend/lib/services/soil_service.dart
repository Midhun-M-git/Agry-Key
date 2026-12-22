import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import 'api_service.dart';
import '../utils/http_json.dart';

const soilGridsCredit =
    'Soil data: ISRIC — World Soil Information, SoilGrids v2.0 (CC BY 4.0)';

class SoilReportItem {
  final int id;
  final int farmerProfileId;
  final int? plotId;
  final double? clayPercent;
  final String? plotName;
  final String? shcNumber;
  final double? phLevel;
  final double? organicCarbonPercent;
  final String nitrogenStatus;
  final String phosphorusStatus;
  final String potassiumStatus;
  final String testingLabName;
  final String? issueDate;

  SoilReportItem({
    required this.id,
    required this.farmerProfileId,
    this.plotId,
    this.clayPercent,
    this.plotName,
    this.shcNumber,
    required this.phLevel,
    required this.organicCarbonPercent,
    required this.nitrogenStatus,
    required this.phosphorusStatus,
    required this.potassiumStatus,
    required this.testingLabName,
    this.issueDate,
  });

  factory SoilReportItem.fromJson(Map<String, dynamic> json) {
    String nutrient(String key) {
      final value = json[key];
      return value is String && const {'LOW', 'MEDIUM', 'HIGH'}.contains(value)
          ? value
          : 'Unknown';
    }

    return SoilReportItem(
      id: json['id'] as int? ?? 0,
      farmerProfileId: json['farmer_profile_id'] as int? ?? 0,
      plotId: json['plot_id'] as int?,
      clayPercent: (json['clay_percent'] as num?)?.toDouble(),
      plotName: json['plot_name'] as String?,
      shcNumber: json['shc_number'] as String?,
      phLevel: (json['ph_level'] as num?)?.toDouble(),
      organicCarbonPercent:
          (json['organic_carbon_percent'] as num?)?.toDouble(),
      nitrogenStatus: nutrient('nitrogen_status'),
      phosphorusStatus: nutrient('phosphorus_status'),
      potassiumStatus: nutrient('potassium_status'),
      testingLabName: json['testing_lab_name'] as String? ?? 'Not reported',
      issueDate: json['issue_date'] as String?,
    );
  }
}

class SoilRecommendationItem {
  final String inputName;
  final String purpose;
  final String applicationGuidance;

  SoilRecommendationItem({
    required this.inputName,
    required this.purpose,
    required this.applicationGuidance,
  });

  factory SoilRecommendationItem.fromJson(Map<String, dynamic> json) {
    return SoilRecommendationItem(
      inputName: json['input_name'] as String? ?? '',
      purpose: json['purpose'] as String? ?? '',
      applicationGuidance: json['application_guidance'] as String? ?? '',
    );
  }
}

class SoilHealthData {
  final String district;
  final String soilType;
  final List<SoilRecommendationItem> recommendations;
  final List<SoilReportItem> userReports;

  SoilHealthData({
    required this.district,
    required this.soilType,
    required this.recommendations,
    required this.userReports,
  });
}

class SoilService {
  static Future<SoilReportItem> submitReport({
    required int profileId,
    required int plotId,
    required String lab,
    required String issueDate,
    required double ph,
    double? organicCarbon,
    double? clay,
    String? number,
    String? nitrogen,
    String? phosphorus,
    String? potassium,
  }) async {
    final response = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/soil/report',
      body: {
        'farmer_profile_id': profileId,
        'plot_id': plotId,
        'testing_lab_name': lab,
        'issue_date': issueDate,
        'ph_level': ph,
        if (organicCarbon != null) 'organic_carbon_percent': organicCarbon,
        if (clay != null) 'clay_percent': clay,
        if (number != null && number.isNotEmpty) 'shc_number': number,
        if (nitrogen != null) 'nitrogen_status': nitrogen,
        if (phosphorus != null) 'phosphorus_status': phosphorus,
        if (potassium != null) 'potassium_status': potassium,
      },
    );
    final saved = SoilReportItem.fromJson(response);
    if (saved.id <= 0 ||
        saved.plotId != plotId ||
        saved.farmerProfileId != profileId ||
        (clay != null && saved.clayPercent != clay)) {
      throw const FormatException('Could not confirm the saved report');
    }
    return saved;
  }

  static Future<SoilHealthData> getSoilHealth({
    required String district,
    required String soilType,
    int? farmerProfileId,
  }) async {
    List<SoilRecommendationItem> recommendations = [];
    List<SoilReportItem> userReports = [];

    if (district.trim().isEmpty) {
      return SoilHealthData(
        district: '',
        soilType: soilType,
        recommendations: [],
        userReports: [],
      );
    }

    // General guidance only. Local values come from the authenticated resolver.
    try {
      final recUri = Uri.parse(
        '${ApiConfig.baseUrl}/api/v1/soil/recommendations?district=${Uri.encodeComponent(district)}&soil_type=${Uri.encodeComponent(soilType)}',
      );
      final res = await http.get(recUri).timeout(const Duration(seconds: 10));
      if (res.statusCode == 200) {
        final decoded = decodeJsonUtf8(res) as Map<String, dynamic>;
        final rawRecs = decoded['recommendations'] as List<dynamic>? ?? [];
        recommendations = rawRecs
            .map((r) =>
                SoilRecommendationItem.fromJson(r as Map<String, dynamic>))
            .toList();
      }
    } catch (_) {}

    // 2. Fetch authenticated user reports if profileId exists
    if (farmerProfileId != null && farmerProfileId > 0) {
      try {
        final decoded = await ApiService.requestJson(
            method: 'GET',
            endpoint: '/api/v1/soil/report?farmer_profile_id=$farmerProfileId');
        final rawReports = decoded['reports'] as List<dynamic>? ?? [];
        userReports = rawReports
            .map((r) => SoilReportItem.fromJson(r as Map<String, dynamic>))
            .toList();
      } catch (_) {}
    }

    return SoilHealthData(
      district: district,
      soilType: soilType,
      recommendations: recommendations,
      userReports: userReports,
    );
  }
}
