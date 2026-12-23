import 'package:flutter/services.dart';
import '../services/tts_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../utils/farm_tool.dart';
import '../utils/localization.dart';
import 'farm_map_measurement_screen.dart';
import 'crop_advisory_screen.dart';
import 'soil_health_screen.dart';
import 'weather_screen.dart';
import 'crop_calendar_screen.dart';
import 'equipment_screen.dart';
import 'profit_intelligence_screen.dart';
import 'market_screen.dart';
import 'farmer_products_screen.dart';
import 'farmer_orders_screen.dart';
import 'buyer_screen.dart';
import 'marketplace_screen.dart';
import 'blockchain_verify_screen.dart';
import 'schemes_screen.dart';
import 'community_screen.dart';
import 'experts_screen.dart';
import 'alerts_screen.dart';
import 'profile_screen.dart';
import 'ai_assistant_screen.dart';

Widget farmDestination(FarmTool tool,
        {String? planted, int? plotId, VoidCallback? harvest}) =>
    switch (tool) {
      FarmTool.map =>
        const FarmMapMeasurementScreen(saveDirectlyToBackend: true),
      FarmTool.crops => const CropAdvisoryScreen(),
      FarmTool.soil => SoilHealthScreen(initialPlotId: plotId),
      FarmTool.weather => const WeatherScreen(),
      FarmTool.calendar => const CropCalendarScreen(),
      FarmTool.equipment => const EquipmentScreen(),
      FarmTool.profit => const ProfitIntelligenceScreen(),
      FarmTool.prices => const MarketScreen(),
      FarmTool.products => const FarmerProductsScreen(),
      FarmTool.orders => const FarmerOrdersScreen(),
      FarmTool.buyers => const BuyerScreen(),
      FarmTool.market => const MarketplaceScreen(),
      FarmTool.verify => const BlockchainVerifyScreen(),
      FarmTool.schemes => const SchemesScreen(),
      FarmTool.community => const CommunityScreen(),
      FarmTool.experts => const ExpertsScreen(),
      FarmTool.alerts => const AlertsScreen(),
      FarmTool.profile => const ProfileScreen(),
      FarmTool.chat => AIAssistantScreen(plantedCrop: planted),
      FarmTool.harvest => throw StateError('Harvest needs a selected field'),
      FarmTool.services =>
        AllServicesScreen(harvest: harvest, planted: planted, plotId: plotId),
    };

class FarmTiles extends StatelessWidget {
  final List<FarmTool> tools;
  final ValueChanged<FarmTool> open;
  const FarmTiles(this.tools, {super.key, required this.open});
  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, box) {
        final count =
            (box.maxWidth / (MediaQuery.textScalerOf(context).scale(14) * 7.4))
                .floor()
                .clamp(1, 3);
        final width = (box.maxWidth - 10 * (count - 1)) / count;
        Widget tile(FarmTool tool) => SizedBox(
            width: width,
            child: Material(
                color: Colors.white,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(20),
                    side: const BorderSide(color: Color(0xffdfebe2))),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                    onLongPress: () => TTSService.speak(tool.label),
                    onTap: () {
                      TTSService.stop();
                      open(tool);
                    },
                    child: Padding(
                        padding: const EdgeInsets.symmetric(
                            vertical: 12, horizontal: 4),
                        child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              CircleAvatar(
                                  radius: 21,
                                  backgroundColor: const [
                                    Color(0xffe1f4d4),
                                    Color(0xffffefc8),
                                    Color(0xffd9efef)
                                  ][tool.index % 3],
                                  child: Icon(tool.icon,
                                      color: const Color(0xff164837),
                                      size: 25)),
                              const SizedBox(height: 7),
                              Text(tool.label,
                                  textAlign: TextAlign.center,
                                  style: const TextStyle(
                                      fontSize: 14,
                                      fontWeight: FontWeight.w600,
                                      color: Color(0xff163b2a)))
                            ])))));
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          for (int start = 0; start < tools.length; start += count) ...[
            if (start > 0) const SizedBox(height: 10),
            IntrinsicHeight(
                child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                  for (int i = start;
                      i < tools.length && i < start + count;
                      i++) ...[
                    if (i > start) const SizedBox(width: 10),
                    tile(tools[i]),
                  ]
                ])),
          ]
        ]);
      });
}

class AllServicesScreen extends ConsumerWidget {
  final VoidCallback? harvest;
  final String? planted;
  final int? plotId;
  const AllServicesScreen({super.key, this.harvest, this.planted, this.plotId});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    AppState.watchAll(ref);
    void open(FarmTool tool) {
      if (tool == FarmTool.harvest) {
        harvest?.call();
        return;
      }
      Navigator.push(
          context,
          MaterialPageRoute(
              builder: (_) =>
                  farmDestination(tool, planted: planted, plotId: plotId)));
    }

    Widget group(String title, List<FarmTool> items) =>
        Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Padding(
              padding: const EdgeInsets.only(top: 20, bottom: 12),
              child: Text(title,
                  style: Theme.of(context)
                      .textTheme
                      .titleLarge
                      ?.copyWith(fontWeight: FontWeight.bold))),
          FarmTiles(items, open: open)
        ]);
    return Scaffold(
        backgroundColor: const Color(0xfff4f8f3),
        appBar: AppBar(
            systemOverlayStyle: SystemUiOverlayStyle.light,
            title: Text(L10n.get('All services', 'എല്ലാ സേവനങ്ങളും',
                'सभी सेवाएँ', 'அனைத்து சேவைகள்')),
            backgroundColor: const Color(0xff103f35),
            foregroundColor: Colors.white,
            actions: [
              IconButton(
                  icon: const Icon(Icons.mic),
                  tooltip: L10n.get('Talk', 'സംസാരിക്കാം'),
                  onPressed: () => Navigator.push(
                      context,
                      MaterialPageRoute(
                          builder: (_) => AIAssistantScreen(
                              voiceFirst: true,
                              plantedCrop: planted,
                              onHarvest: harvest))))
            ]),
        body: ListView(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 32),
            children: [
              Padding(
                  padding: const EdgeInsets.only(top: 14),
                  child: Row(children: [
                    const Icon(Icons.touch_app_outlined,
                        color: Color(0xff285a44)),
                    const SizedBox(width: 8),
                    Expanded(
                        child: Text(L10n.get(
                            'Hold any picture to hear its name.',
                            'പേര് കേൾക്കാൻ ചിത്രത്തിൽ അമർത്തിപ്പിടിക്കൂ.',
                            'नाम सुनने के लिए चित्र दबाए रखें।',
                            'பெயரைக் கேட்க படத்தை அழுத்திப் பிடிக்கவும்.'))),
                    IconButton(
                      tooltip: L10n.get('Listen', 'കേൾക്കുക', 'सुनें', 'கேள்'),
                      icon: const Icon(Icons.volume_up_rounded,
                          color: Color(0xff163f26)),
                      onPressed: () => TTSService.speak(L10n.get(
                        'Hold any picture to hear its name.',
                        'പേര് കേൾക്കാൻ ഏത് ചിത്രത്തിലും അമർത്തിപ്പിടിക്കൂ.',
                        'नाम सुनने के लिए किसी भी चित्र को दबाए रखें।',
                        'பெயரைக் கேட்க எந்தப் படத்தையும் அழுத்திப் பிடிக்கவும்.',
                      )),
                    ),
                  ])),
              group(
                  L10n.get(
                      'My farm', 'എന്റെ കൃഷിയിടം', 'मेरा खेत', 'என் பண்ணை'),
                  [
                    FarmTool.map,
                    FarmTool.crops,
                    FarmTool.soil,
                    FarmTool.weather,
                    FarmTool.calendar,
                    FarmTool.equipment,
                  ]),
              group(
                  L10n.get('Income and sales', 'വരുമാനവും വിൽപ്പനയും',
                      'आय और बिक्री', 'வருமானம் மற்றும் விற்பனை'),
                  [
                    if (harvest != null) FarmTool.harvest,
                    FarmTool.profit,
                    FarmTool.prices,
                    FarmTool.products,
                    FarmTool.orders,
                    FarmTool.buyers,
                    FarmTool.market,
                    FarmTool.verify
                  ]),
              group(
                  L10n.get('Help and account', 'സഹായവും അക്കൗണ്ടും', 'सहायता',
                      'உதவி'),
                  [
                    FarmTool.schemes,
                    FarmTool.community,
                    FarmTool.experts,
                    FarmTool.alerts,
                    FarmTool.profile,
                    FarmTool.chat
                  ])
            ]));
  }
}
