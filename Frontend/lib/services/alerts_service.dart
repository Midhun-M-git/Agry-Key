import '../core/api_config.dart';
import '../models/notification.dart';
import 'api_service.dart';
import '../utils/http_json.dart';

class AlertsService {
  /// Test hook for mocking alerts in widget tests
  static Future<List<AppNotification>> Function({bool unreadOnly, String? alertType})? mockFetchAlerts;

  /// Fetches notifications and agricultural alerts for the logged-in user.
  static Future<List<AppNotification>> fetchAlerts({
    bool unreadOnly = false,
    String? alertType,
  }) async {
    if (mockFetchAlerts != null) {
      return mockFetchAlerts!(unreadOnly: unreadOnly, alertType: alertType);
    }
    try {
      final queryParams = <String, String>{};
      if (unreadOnly) queryParams['unread_only'] = 'true';
      if (alertType != null) queryParams['alert_type'] = alertType;

      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/notifications').replace(
        queryParameters: queryParams.isNotEmpty ? queryParams : null,
      );

      final response = await ApiService.requestWithAuth(method: 'GET', uri: uri);

      if (response.statusCode == 200) {
        final list = decodeJsonUtf8(response) as List<dynamic>;
        return list.map((item) => AppNotification.fromJson(item as Map<String, dynamic>)).toList();
      }
    } catch (_) {}

    // Not authenticated or network unavailable — return empty list
    return _getEmptyAlerts();
  }

  /// Marks a specific notification as read.
  static Future<bool> markAsRead(int notificationId) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/notifications/mark-read/$notificationId');
      final response = await ApiService.requestWithAuth(method: 'POST', uri: uri);
      return response.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// Updates user alert subscriptions across weather, market, schemes, disease, etc.
  static Future<bool> subscribeToAlerts(List<String> alertTypes) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/notifications/subscribe');
      final response = await ApiService.requestWithAuth(
        method: 'POST',
        uri: uri,
        body: {'alert_types': alertTypes},
      );
      return response.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// Triggers a manual sync of real weather alerts from IMD / OpenWeather.
  static Future<int> syncWeatherAlerts({
    required double lat,
    required double lng,
  }) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/notifications/sync-weather-alerts').replace(
        queryParameters: {
          'lat': lat.toString(),
          'lng': lng.toString(),
        },
      );
      final response = await ApiService.requestWithAuth(method: 'POST', uri: uri);
      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        return (data['alerts_created'] as num?)?.toInt() ?? 0;
      }
    } catch (_) {}
    return 0;
  }

  // No fallback data — alerts must come from the real backend.
  // Returns empty list if not authenticated or network unavailable.
  static List<AppNotification> _getEmptyAlerts() => [];
}
