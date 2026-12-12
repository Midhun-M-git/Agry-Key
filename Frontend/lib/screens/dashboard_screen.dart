import 'package:flutter/material.dart';
import '../l10n/app_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../services/weather_service.dart';
import '../models/weather.dart';
import 'location_setup_screen.dart';
import 'all_services_screen.dart';
import 'market_screen.dart';
import 'crop_advisory_screen.dart';
import 'profit_intelligence_screen.dart';
import 'blockchain_verify_screen.dart';
import 'soil_health_screen.dart';
import 'schemes_screen.dart';
import 'community_screen.dart';
import 'profile_screen.dart';
import 'weather_screen.dart';
import 'notifications_screen.dart';
import 'ai_assistant_screen.dart';
import 'settings_screen.dart';
import 'alerts_screen.dart';
import 'farmer_products_screen.dart';
import 'farmer_orders_screen.dart';
import '../services/update_service.dart';
import '../services/tts_service.dart';
import '../services/token_service.dart';
import '../widgets/voice_companion_bar.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  WeatherData? _weatherData;
  bool _isWeatherLoading = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _checkLocationAndLoad();
      if (mounted) {
        UpdateService.checkForUpdate(context);
      }
    });
  }

  Future<void> _checkLocationAndLoad() async {
    final isConfirmed = await TokenService.isLocationConfirmed();
    final session = await TokenService.loadSession();

    if (!isConfirmed || (session.district.isEmpty && AppState.district.isEmpty)) {
      if (!mounted) return;
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => const LocationSetupScreen(),
        ),
      ).then((_) async {
        final confirmedAfter = await TokenService.isLocationConfirmed();
        if (confirmedAfter) {
          _fetchLiveWeather();
        }
      });
      return;
    }
    _fetchLiveWeather();
  }

  void _speakDashboardGreeting(WeatherData weather) {
    if (!mounted) return;
    final l10n = context.l10n;
    final loc = "${weather.district}, ${weather.state}";
    final temp = "${weather.temperature.toStringAsFixed(1)}°C";
    final greeting = l10n.dashboardVoiceGreeting(loc, temp);
    TTSService.speak(greeting);
  }

  Future<void> _fetchLiveWeather() async {
    if (AppState.district.isEmpty) {
      if (mounted) {
        setState(() {
          _weatherData = null;
          _isWeatherLoading = false;
        });
      }
      return;
    }
    if (mounted) {
      setState(() {
        _isWeatherLoading = true;
      });
    }
    try {
      final lat = AppState.latitude != 0.0 ? AppState.latitude : null;
      final lng = AppState.longitude != 0.0 ? AppState.longitude : null;
      final data = await WeatherService.fetchWeather(lat: lat, lng: lng);
      if (mounted) {
        setState(() {
          _weatherData = data;
          _isWeatherLoading = false;
        });
        if (data != null) {
          _speakDashboardGreeting(data);
        }
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _weatherData = null;
          _isWeatherLoading = false;
        });
      }
    }
  }

  String _getGreeting(AppLocalizations l10n) {
    final hour = DateTime.now().hour;
    if (hour < 12) {
      return l10n.dashboardGreetingMorning;
    } else if (hour < 17) {
      return l10n.dashboardGreetingAfternoon;
    } else {
      return l10n.dashboardGreetingEvening;
    }
  }

  @override
  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;
    final appTitle = l10n.appTitle;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),

      appBar: AppBar(
        elevation: 0,
        backgroundColor: Colors.green,
        title: Text(
          appTitle,
          style: const TextStyle(
            fontWeight: FontWeight.bold,
            color: Colors.white,
          ),
        ),
        actions: [
          ValueListenableBuilder<bool>(
            valueListenable: TTSService.muteNotifier,
            builder: (ctx, isMuted, _) {
              return IconButton(
                tooltip: isMuted ? "Unmute Voice Companion" : "Mute Voice Companion",
                icon: Icon(
                  isMuted ? Icons.volume_off : Icons.volume_up,
                  color: isMuted ? Colors.white60 : Colors.white,
                ),
                onPressed: () {
                  setState(() {
                    TTSService.toggleMute();
                  });
                },
              );
            },
          ),

          IconButton(
            onPressed: () {
              Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => const NotificationScreen(),
                ),
              );
            },
            icon: const Icon(
              Icons.notifications_none,
              color: Colors.white,
            ),
          ),

          IconButton(
            onPressed: () {
              Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => const SettingsScreen(),
                ),
              );
            },
            icon: const Icon(
              Icons.settings,
              color: Colors.white,
            ),
          ),
        ],
      ),

      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),

        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            /// Greeting
            Builder(
              builder: (ctx) {
                final greetingStr = AppState.userName.isEmpty
                    ? _getGreeting(l10n)
                    : "${_getGreeting(l10n)}, ${AppState.userName}";
                return Text(
                  greetingStr,
                  style: const TextStyle(
                    fontSize: 26,
                    fontWeight: FontWeight.bold,
                  ),
                );
              },
            ),

            const SizedBox(height: 5),

            /// Location
            Row(
              children: [
                const Icon(
                  Icons.location_on,
                  color: Colors.green,
                  size: 18,
                ),

                const SizedBox(width: 5),

                Expanded(
                  child: Builder(
                    builder: (ctx) {
                      final locStr = AppState.userLocation.isEmpty
                          ? l10n.dashboardLocationNotSet
                          : AppState.userLocation;
                      return Text(
                        locStr,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: Colors.grey,
                          fontSize: 16,
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),
            const SizedBox(height: 5),

            Row(
              children: [
                const Icon(
                  Icons.work,
                  color: Colors.green,
                  size: 18,
                ),
                const SizedBox(width: 5),

                Expanded(
                  child: Builder(
                    builder: (ctx) {
                      final occStr = AppState.userOccupation.isEmpty
                          ? l10n.dashboardOccupationNotSet
                          : AppState.userOccupation;
                      return Text(
                        occStr,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: Colors.green,
                          fontWeight: FontWeight.w600,
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),

            const SizedBox(height: 20),

            /// Weather Card
            Card(
              elevation: 3,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(20),
              ),
              child: InkWell(
                borderRadius: BorderRadius.circular(20),
                onTap: () {
                  if (AppState.district.isEmpty) {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const LocationSetupScreen(),
                      ),
                    ).then((_) {
                      if (AppState.district.isNotEmpty) {
                        _fetchLiveWeather();
                      }
                    });
                  } else {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const WeatherScreen(),
                      ),
                    );
                  }
                },
                child: Padding(
                  padding: const EdgeInsets.all(20),
                  child: AppState.district.isEmpty
                      ? Row(
                          children: [
                            const Icon(Icons.location_off_outlined, color: Colors.amber, size: 40),
                            const SizedBox(width: 16),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Builder(
                                    builder: (ctx) {
                                      final title = l10n.dashboardSelectDistrictLocation;
                                      return Text(
                                        title,
                                        style: const TextStyle(
                                          fontSize: 16,
                                          fontWeight: FontWeight.bold,
                                          color: Colors.black87,
                                        ),
                                      );
                                    },
                                  ),
                                  const SizedBox(height: 4),
                                  Builder(
                                    builder: (ctx) {
                                      final prompt = l10n.dashboardSelectDistrictPrompt;
                                      return Text(
                                        prompt,
                                        style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
                                      );
                                    },
                                  ),
                                ],
                              ),
                            ),
                            const Icon(Icons.chevron_right, color: Colors.grey),
                          ],
                        )
                      : _isWeatherLoading
                          ? const Center(
                              child: Padding(
                                padding: EdgeInsets.all(16.0),
                                child: CircularProgressIndicator(),
                              ),
                            )
                          : _weatherData == null
                              ? Row(
                                  children: [
                                    const Icon(Icons.cloud_off, color: Colors.grey, size: 40),
                                    const SizedBox(width: 16),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Builder(
                                            builder: (ctx) {
                                              final title = l10n.dashboardWeatherUnavailable;
                                              return Text(
                                                title,
                                                style: const TextStyle(
                                                  fontSize: 16,
                                                  fontWeight: FontWeight.bold,
                                                  color: Colors.black87,
                                                ),
                                              );
                                            },
                                          ),
                                          const SizedBox(height: 4),
                                          Builder(
                                            builder: (ctx) {
                                              final retryMsg = l10n.dashboardWeatherRetry;
                                              return Text(
                                                retryMsg,
                                                style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
                                              );
                                            },
                                          ),
                                        ],
                                      ),
                                    ),
                                    const Icon(Icons.refresh, color: Colors.grey),
                                  ],
                                )
                              : Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Row(
                                          children: [
                                            Builder(
                                              builder: (ctx) {
                                                final title = l10n.dashboardTodaysWeather;
                                                return Text(
                                                  title,
                                                  style: const TextStyle(
                                                    fontSize: 16,
                                                    fontWeight: FontWeight.bold,
                                                    color: Colors.black87,
                                                  ),
                                                );
                                              },
                                            ),
                                            const SizedBox(width: 6),
                                            const Icon(Icons.open_in_new, size: 14, color: Colors.grey),
                                          ],
                                        ),
                                        const SizedBox(height: 6),
                                        Row(
                                          children: [
                                            const Icon(Icons.location_on, size: 14, color: Colors.green),
                                            const SizedBox(width: 4),
                                            Builder(
                                              builder: (ctx) {
                                                final locStr = "${_weatherData!.district}, ${_weatherData!.state}";
                                                return Text(
                                                  locStr,
                                                  style: TextStyle(
                                                    fontSize: 13,
                                                    fontWeight: FontWeight.w600,
                                                    color: Colors.green.shade800,
                                                  ),
                                                );
                                              },
                                            ),
                                          ],
                                        ),
                                        const SizedBox(height: 6),
                                        Builder(
                                          builder: (ctx) {
                                            final tempStr = "${_weatherData!.temperature.toStringAsFixed(1)}°C";
                                            return Text(
                                              tempStr,
                                              style: const TextStyle(
                                                fontSize: 32,
                                                fontWeight: FontWeight.bold,
                                                color: Colors.green,
                                              ),
                                            );
                                          },
                                        ),
                                        Builder(
                                          builder: (ctx) {
                                            final condStr = "${_weatherData!.condition} · ${l10n.dashboardWeatherHumidity}: ${_weatherData!.humidity}%";
                                            return Text(
                                              condStr,
                                              style: TextStyle(
                                                color: Colors.grey.shade700,
                                                fontSize: 13,
                                              ),
                                            );
                                          },
                                        ),
                                      ],
                                    ),
                                    Column(
                                      children: [
                                        const Icon(
                                          Icons.wb_sunny,
                                          size: 56,
                                          color: Colors.orange,
                                        ),
                                        const SizedBox(height: 4),
                                        Builder(
                                          builder: (ctx) {
                                            final tapStr = l10n.dashboardTapForDetails;
                                            return Text(
                                              tapStr,
                                              style: const TextStyle(
                                                fontSize: 11,
                                                color: Colors.grey,
                                              ),
                                            );
                                          },
                                        ),
                                      ],
                                    ),
                                  ],
                                ),
                ),
              ),
            ),

            const SizedBox(height: 20),
            Card(
              child: ListTile(
                leading: const Icon(
                  Icons.campaign,
                  color: Colors.green,
                ),
                title: Builder(
                  builder: (ctx) {
                    final title = l10n.dashboardFarmerAlerts;
                    return Text(title);
                  },
                ),
                subtitle: Builder(
                  builder: (ctx) {
                    final sub = l10n.dashboardAlertsSubtitle;
                    return Text(sub);
                  },
                ),
                trailing: const Icon(
                  Icons.arrow_forward_ios,
                ),
                onTap: () {
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => const AlertsScreen(),
                    ),
                  );
                },
              ),
            ),

            /// Voice Assistant
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(20),

              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  colors: [
                    Colors.green,
                    Color(0xFF4CAF50),
                  ],
                ),
                borderRadius:
                    BorderRadius.circular(20),
              ),

              child: Column(
                children: [
                  const Icon(
                    Icons.mic,
                    color: Colors.white,
                    size: 50,
                  ),

                  const SizedBox(height: 10),

                  Builder(
                    builder: (ctx) {
                      final askTitle = l10n.dashboardAskAgriKey;
                      return Text(
                        askTitle,
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 22,
                          fontWeight: FontWeight.bold,
                        ),
                      );
                    },
                  ),

                  const SizedBox(height: 8),

                  Builder(
                    builder: (ctx) {
                      final askSub = l10n.dashboardAskAgriKeySub;
                      return Text(
                        askSub,
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          color: Colors.white,
                        ),
                      );
                    },
                  ),

                  const SizedBox(height: 15),

                  ElevatedButton.icon(
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const AIAssistantScreen(),
                        ),
                      );
                    },
                    icon: const Icon(Icons.mic),
                    label: Builder(
                      builder: (ctx) {
                        final startSpeaking = l10n.dashboardStartSpeaking;
                        return Text(startSpeaking);
                      },
                    ),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 16),

            // AI Crop Income Planner Hero Card
            GestureDetector(
              onTap: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const CropAdvisoryScreen(),
                  ),
                );
              },
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: [
                      const Color(0xFF1B5E20),
                      Colors.green.shade800,
                    ],
                  ),
                  borderRadius: BorderRadius.circular(18),
                  boxShadow: [
                    BoxShadow(
                      color: Colors.green.withOpacity(0.2),
                      blurRadius: 10,
                      offset: const Offset(0, 4),
                    )
                  ],
                ),
                child: Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.white.withOpacity(0.15),
                        shape: BoxShape.circle,
                      ),
                      child: const Icon(Icons.auto_graph_rounded, color: Colors.white, size: 28),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Flexible(
                                child: Builder(
                                  builder: (ctx) {
                                    final plannerTitle = l10n.dashboardCropIncomePlannerTitle;
                                    return Text(
                                      plannerTitle,
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 16,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    );
                                  },
                                ),
                              ),
                              const SizedBox(width: 6),
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                decoration: BoxDecoration(
                                  color: Colors.amber,
                                  borderRadius: BorderRadius.circular(6),
                                ),
                                child: Builder(
                                  builder: (ctx) {
                                    final newBadge = l10n.dashboardNewBadge;
                                    return Text(
                                      newBadge,
                                      style: const TextStyle(fontSize: 9, fontWeight: FontWeight.bold, color: Colors.black),
                                    );
                                  },
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Builder(
                            builder: (ctx) {
                              final plannerSub = l10n.dashboardCropIncomePlannerSub;
                              return Text(
                                plannerSub,
                                style: TextStyle(color: Colors.white.withOpacity(0.9), fontSize: 11),
                              );
                            },
                          ),
                        ],
                      ),
                    ),
                    const Icon(Icons.arrow_forward_ios, color: Colors.white, size: 16),
                  ],
                ),
              ),
            ),

            const SizedBox(height: 25),

            Builder(
              builder: (ctx) {
                final qaTitle = l10n.dashboardQuickActions;
                return Text(
                  qaTitle,
                  style: const TextStyle(
                    fontSize: 22,
                    fontWeight: FontWeight.bold,
                  ),
                );
              },
            ),

            const SizedBox(height: 15),

            GridView.count(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              crossAxisCount: 3,
              crossAxisSpacing: 12,
              mainAxisSpacing: 12,
              childAspectRatio: 1.0,
              children: [
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const FarmerProductsScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.inventory_2,
                    l10n.dashboardActionProducts,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const WeatherScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.cloud,
                    l10n.dashboardActionWeather,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const MarketScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.trending_up,
                    l10n.dashboardActionMarket,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const SoilHealthScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.water_drop,
                    l10n.dashboardActionSoil,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const CropAdvisoryScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.grass,
                    l10n.dashboardActionCrop,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const ProfitIntelligenceScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.payments,
                    'Profit Intel',
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const BlockchainVerifyScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.verified_user,
                    l10n.dashboardActionAntiFraud,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const SchemesScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.account_balance,
                    l10n.dashboardActionSchemes,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const CommunityScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.people,
                    l10n.dashboardActionCommunity,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const FarmerOrdersScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.shopping_bag,
                    l10n.dashboardActionOrders,
                  ),
                ),
                GestureDetector(
                  onTap: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const AIAssistantScreen(),
                      ),
                    );
                  },
                  child: actionCard(
                    Icons.smart_toy,
                    l10n.dashboardActionAIAssistant,
                  ),
                ),
              ],
            ),

            const SizedBox(height: 15),

            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: () {
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (context) => const AllServicesScreen(),
                    ),
                  );
                },
                icon: const Icon(Icons.grid_view),
                label: Builder(
                  builder: (ctx) {
                    final viewAll = l10n.dashboardViewAllServices;
                    return Text(viewAll);
                  },
                ),
              ),
            ),
            const SizedBox(height: 25),

            Builder(
              builder: (ctx) {
                final recTitle = l10n.dashboardAiRecommendation;
                return Text(
                  recTitle,
                  style: const TextStyle(
                    fontSize: 22,
                    fontWeight: FontWeight.bold,
                  ),
                );
              },
            ),

            const SizedBox(height: 10),

            Card(
              color: Colors.green.shade50,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Builder(
                  builder: (ctx) {
                    final recBody = l10n.dashboardAiRecommendationBody;
                    return Text(
                      recBody,
                      style: const TextStyle(
                        fontSize: 16,
                      ),
                    );
                  },
                ),
              ),
            ),
            const SizedBox(height: 20),

            Builder(
              builder: (ctx) {
                final vetTitle = l10n.dashboardNearbyVetServices;
                return Text(
                  vetTitle,
                  style: const TextStyle(
                    fontSize: 22,
                    fontWeight: FontWeight.bold,
                  ),
                );
              },
            ),

            const SizedBox(height: 10),

            Card(
              elevation: 2,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Icon(Icons.medical_services, color: Colors.green.shade800),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Builder(
                            builder: (ctx) {
                              final supportTitle = l10n.dashboardEmergencyVetSupport;
                              return Text(
                                supportTitle,
                                style: TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.bold,
                                  color: Colors.green.shade900,
                                ),
                              );
                            },
                          ),
                        ),
                      ],
                    ),
                    const Divider(height: 20),
                    // Service row
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        CircleAvatar(
                          backgroundColor: Colors.green.shade100,
                          child: Icon(Icons.local_hospital, color: Colors.green.shade800),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Builder(
                                builder: (ctx) {
                                  final polyclinic = l10n.dashboardVetPolyclinic;
                                  return Text(
                                    polyclinic,
                                    style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14),
                                  );
                                },
                              ),
                              const SizedBox(height: 4),
                              Builder(
                                builder: (ctx) {
                                  final hospital = l10n.dashboardVetHospitalSub;
                                  return Text(
                                    hospital,
                                    style: const TextStyle(fontSize: 12, color: Colors.black54),
                                  );
                                },
                              ),
                              const SizedBox(height: 10),
                              SizedBox(
                                width: double.infinity,
                                child: ElevatedButton.icon(
                                  onPressed: () {
                                    ScaffoldMessenger.of(context).showSnackBar(
                                      SnackBar(
                                        content: Builder(
                                          builder: (ctx) {
                                            final helplineStr = l10n.dashboardCallingVetHelpline;
                                            return Text(helplineStr);
                                          },
                                        ),
                                      ),
                                    );
                                  },
                                  icon: const Icon(Icons.call, size: 16),
                                  label: Builder(
                                    builder: (ctx) {
                                      final callStr = l10n.dashboardCall1962;
                                      return Text(callStr);
                                    },
                                  ),
                                  style: ElevatedButton.styleFrom(
                                    backgroundColor: Colors.green.shade700,
                                    foregroundColor: Colors.white,
                                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                                    shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(8),
                                    ),
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),

            const SizedBox(height: 20),
          ],
        ),
      ),

      bottomNavigationBar: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const VoiceCompanionBar(),
          BottomNavigationBar(
            currentIndex: 0,
            onTap: (index) {
              if (index == 1) {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const MarketScreen(),
                  ),
                );
              }
              if (index == 2) {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const SchemesScreen(),
                  ),
                );
              }
              if (index == 3) {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const CommunityScreen(),
                  ),
                );
              }
              if (index == 4) {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => const ProfileScreen(),
                  ),
                );
              }
            },
            selectedItemColor: Colors.green,
            type: BottomNavigationBarType.fixed,
            items: [
              BottomNavigationBarItem(
                icon: const Icon(Icons.home),
                label: l10n.dashboardNavHome,
              ),
              BottomNavigationBarItem(
                icon: const Icon(Icons.store),
                label: l10n.dashboardNavMarket,
              ),
              BottomNavigationBarItem(
                icon: const Icon(Icons.account_balance),
                label: l10n.dashboardNavSchemes,
              ),
              BottomNavigationBarItem(
                icon: const Icon(Icons.people),
                label: l10n.dashboardNavCommunity,
              ),
              BottomNavigationBarItem(
                icon: const Icon(Icons.person),
                label: l10n.dashboardNavProfile,
              ),
            ],
          ),
        ],
      ),
    );
  }

  static Widget actionCard(
    IconData icon,
    String title,
  ) {
    return Card(
      elevation: 3,
      shape: RoundedRectangleBorder(
        borderRadius:
            BorderRadius.circular(15),
      ),

      child: Padding(
        padding: const EdgeInsets.all(4),
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: Column(
            mainAxisAlignment:
                MainAxisAlignment.center,

            children: [
              Icon(
                icon,
                color: Colors.green,
                size: 40,
              ),

              const SizedBox(height: 10),

              Text(
                title,
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 12,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
