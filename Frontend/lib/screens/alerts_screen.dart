import 'package:flutter/material.dart';
import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../models/farm.dart';
import '../models/notification.dart';
import '../services/alerts_service.dart';
import '../widgets/error_widget.dart';
import '../widgets/loading_widget.dart';
import '../widgets/notification_card.dart';

class AlertsScreen extends StatefulWidget {
  const AlertsScreen({super.key});

  @override
  State<AlertsScreen> createState() => _AlertsScreenState();
}

class _AlertsScreenState extends State<AlertsScreen> {
  List<AppNotification> _alerts = [];
  bool _isLoading = true;
  String? _errorMessage;
  String? _selectedCategory;

  @override
  void initState() {
    super.initState();
    _loadAlerts();
  }

  Future<void> _loadAlerts() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final list = await AlertsService.fetchAlerts(alertType: _selectedCategory);
      if (mounted) {
        setState(() {
          _alerts = list;
          _isLoading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _errorMessage = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _markRead(AppNotification alert) async {
    if (alert.isRead) return;
    await AlertsService.markAsRead(alert.id);
    setState(() {
      final index = _alerts.indexWhere((a) => a.id == alert.id);
      if (index != -1) {
        _alerts[index] = AppNotification(
          id: alert.id,
          title: alert.title,
          message: alert.message,
          alertType: alert.alertType,
          isRead: true,
          createdAt: alert.createdAt,
          targetRoute: alert.targetRoute,
          metadata: alert.metadata,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final l10n = context.l10n;

    final unreadCount = _alerts.where((a) => !a.isRead).length;
    final titleText = unreadCount > 0 ? "${l10n.alertsTitle} ($unreadCount)" : l10n.alertsTitle;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        title: Text(
          titleText,
          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            icon: const Icon(Icons.cloud_sync, color: Colors.white),
            tooltip: l10n.actionSyncWeather,
            onPressed: () async {
              final farm = AppState.activeFarm;
              final lat = farm.latitude;
              final lng = farm.longitude;
              if (!SavedFarmProfile.validCoordinates(lat, lng)) {
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text(
                        l10n.isMalayalam
                            ? 'കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ ലഭിക്കാൻ ആദ്യം കൃഷിയിടത്തിന്റെ സ്ഥലം നൽകുക.'
                            : 'Set your farm location first to sync weather alerts.',
                      ),
                    ),
                  );
                }
                return;
              }
              final count = await AlertsService.syncWeatherAlerts(
                lat: lat,
                lng: lng,
              );
              if (mounted) {
                final msg = "${l10n.alertsWeatherSynced} ($count)";
                ScaffoldMessenger.of(context).showSnackBar(
                  SnackBar(content: Text(msg)),
                );
                _loadAlerts();
              }
            },
          ),
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            onPressed: _loadAlerts,
            tooltip: l10n.actionRefresh,
          ),
        ],
      ),
      body: Column(
        children: [
          // Filter Chips (only active generators: All, Weather, Orders)
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            child: Row(
              children: [
                _buildFilterChip(l10n.filterAll, null),
                _buildFilterChip(l10n.filterWeather, 'WEATHER'),
                _buildFilterChip(l10n.filterOrders, 'ORDER'),
              ],
            ),
          ),
          Expanded(
            child: _isLoading
                ? LoadingWidget(message: l10n.alertsLoading)
                : _errorMessage != null && _alerts.isEmpty
                    ? AppErrorWidget(
                        message: _errorMessage!,
                        onRetry: _loadAlerts,
                      )
                    : _alerts.isEmpty
                        ? Center(
                            child: Padding(
                              padding: const EdgeInsets.all(24),
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  Icon(Icons.notifications_none, size: 64, color: Colors.grey.shade400),
                                  const SizedBox(height: 12),
                                  Text(
                                    l10n.alertsNoActive,
                                    textAlign: TextAlign.center,
                                    style: TextStyle(fontSize: 16, color: Colors.grey.shade600),
                                  ),
                                ],
                              ),
                            ),
                          )
                        : RefreshIndicator(
                            onRefresh: _loadAlerts,
                            child: ListView.builder(
                              physics: const AlwaysScrollableScrollPhysics(),
                              padding: const EdgeInsets.only(bottom: 24),
                              itemCount: _alerts.length,
                              itemBuilder: (context, index) {
                                final alert = _alerts[index];
                                return NotificationCard(
                                  notification: alert,
                                  onTap: () => _markRead(alert),
                                  onDismiss: () {
                                    setState(() {
                                      _alerts.removeAt(index);
                                    });
                                  },
                                );
                              },
                            ),
                          ),
          ),
        ],
      ),
    );
  }

  Widget _buildFilterChip(String label, String? category) {
    final isSelected = _selectedCategory == category;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: FilterChip(
        label: Text(label),
        selected: isSelected,
        selectedColor: Colors.green.shade100,
        checkmarkColor: Colors.green.shade900,
        labelStyle: TextStyle(
          color: isSelected ? Colors.green.shade900 : Colors.black87,
          fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
        ),
        onSelected: (_) {
          setState(() {
            _selectedCategory = category;
          });
          _loadAlerts();
        },
      ),
    );
  }
}
