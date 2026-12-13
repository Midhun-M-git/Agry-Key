import 'package:flutter/material.dart';
import '../utils/localization.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:geocoding/geocoding.dart';
import 'package:latlong2/latlong.dart';

import '../core/app_state.dart';
import '../services/token_service.dart';
import '../widgets/voice_text_field.dart';
import 'dashboard_screen.dart';
import 'buyer_dashboard_screen.dart';
import 'farm_map_measurement_screen.dart';

class LocationSetupScreen extends ConsumerStatefulWidget {
  const LocationSetupScreen({super.key});

  @override
  _LocationSetupScreenState createState() =>
      _LocationSetupScreenState();
}

class _LocationSetupScreenState
  extends ConsumerState<LocationSetupScreen> {

  final TextEditingController locationController =
      TextEditingController();

  bool isLoading = false;
Future<void> getCurrentLocation() async {

    setState(() {
      isLoading = true;
    });

    try {

      bool serviceEnabled =
          await Geolocator.isLocationServiceEnabled();

      if (!serviceEnabled) {
        setState(() {
          isLoading = false;
        });
        return;
      }

      LocationPermission permission =
          await Geolocator.checkPermission();

      if (permission ==
          LocationPermission.denied) {
        permission =
            await Geolocator.requestPermission();
      }

      if (permission ==
              LocationPermission.denied ||
          permission ==
              LocationPermission.deniedForever) {

        setState(() {
          isLoading = false;
        });

        return;
      }

      Position position =
          await Geolocator.getCurrentPosition(
        desiredAccuracy:
            LocationAccuracy.high,
      );

      List<Placemark> placemarks =
          await placemarkFromCoordinates(
        position.latitude,
        position.longitude,
      );

      Placemark place = placemarks.first;
      String district = place.subAdministrativeArea?.isNotEmpty == true
          ? place.subAdministrativeArea!
          : (place.locality?.isNotEmpty == true ? place.locality! : "");
      String state = place.administrativeArea ?? "";
      String detectedLocation = "${district.isNotEmpty ? district : place.locality}, $state, ${place.country}";

      setState(() {
        locationController.text = detectedLocation;
      });

      ref.read(locationProvider.notifier).update(
        userLocation: detectedLocation,
        latitude: position.latitude,
        longitude: position.longitude,
        regionState: state,
        district: district,
      );

      AppState.userLatitude = position.latitude;
      AppState.userLongitude = position.longitude;
      AppState.latitude = position.latitude;
      AppState.longitude = position.longitude;
      AppState.district = district;
      AppState.state = state;

    } catch (e) {

      ScaffoldMessenger.of(context)
          .showSnackBar(
        SnackBar(
          content: Text(
            "Location Error: $e",
          ),
        ),
      );
    }

    setState(() {
      isLoading = false;
    });
  }

  @override
  void dispose() {
    locationController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);

    return Scaffold(

      backgroundColor:
          const Color(0xFFF5FAF5),

      body: SafeArea(

        child: SingleChildScrollView(

          padding:
              const EdgeInsets.all(20),

          child: Column(

            children: [

              LinearProgressIndicator(
                value: 1,
                color: Colors.green,
                backgroundColor:
                    Colors.grey.shade300,
              ),

              const SizedBox(height: 25),

              Container(
                height: 100,
                width: 100,

                decoration: BoxDecoration(
                  color:
                      Colors.green.shade100,
                  shape: BoxShape.circle,
                ),

                child: const Icon(
                  Icons.location_on,
                  color: Colors.green,
                  size: 55,
                ),
              ),

              const SizedBox(height: 20),

              Text(
                L10n.get(
                  "Choose Your Location",
                  "നിങ്ങളുടെ സ്ഥലം തിരഞ്ഞെടുക്കുക",
                  "अपना स्थान चुनें",
                  "உங்கள் இருப்பிடத்தைத் தேர்ந்தெடுக்கவும்",
                ),

                textAlign:
                    TextAlign.center,

                style: const TextStyle(
                  fontSize: 24,
                  fontWeight:
                      FontWeight.bold,
                ),
              ),

              const SizedBox(height: 10),

              Text(
                L10n.get(
                  "Weather, market prices and AI recommendations need your location.",
                  "കാലാവസ്ഥ, മാർക്കറ്റ് വില, AI ശുപാർശകൾക്കായി നിങ്ങളുടെ സ്ഥലം ആവശ്യമാണ്.",
                  "मौसम, बाजार मूल्य और AI सिफारिशों के लिए आपका स्थान आवश्यक है।",
                  "வானிலை, சந்தை விலை மற்றும் AI பரிந்துரைகளுக்கு உங்கள் இருப்பிடம் தேவை.",
                ),

                textAlign:
                    TextAlign.center,

                style: const TextStyle(
                  color: Colors.grey,
                ),
              ),

              const SizedBox(height: 30),

              Card(

                elevation: 4,

                shape:
                    RoundedRectangleBorder(
                  borderRadius:
                      BorderRadius.circular(
                    20,
                  ),
                ),

                child: Padding(

                  padding:
                      const EdgeInsets.all(
                    20,
                  ),

                  child: Column(

                    children: [

                      SizedBox(
                        width:
                            double.infinity,
                        height: 55,

                        child:
                            ElevatedButton.icon(

                          onPressed:
                              isLoading
                                  ? null
                                  : getCurrentLocation,

                          icon: const Icon(
                            Icons.my_location,
                          ),

                          label: Text(
                            isLoading
                                ? "Loading..."
                                : L10n.get(
                                    "Use GPS Location",
                                    "GPS സ്ഥലം ഉപയോഗിക്കുക",
                                    "GPS स्थान उपयोग करें",
                                    "GPS இருப்பிடத்தைப் பயன்படுத்தவும்",
                                  ),
                          ),
                        ),
                      ),

                      const SizedBox(
                        height: 20,
                      ),

                      VoiceTextField(
                        controller:
                            locationController,

                        hintText: L10n.get(
                          "Enter Location",
                          "സ്ഥലം നൽകുക",
                          "स्थान दर्ज करें",
                          "இருப்பிடத்தை உள்ளிடவும்",
                        ),
                      ),

                      const SizedBox(
                        height: 15,
                      ),

                      Card(
                        color:
                            Colors.green
                                .shade50,

                        child: Padding(
                          padding:
                              const EdgeInsets
                                  .all(12),

                          child: Row(
                            children: [

                              const Icon(
                                Icons.info,
                                color:
                                    Colors.green,
                              ),

                              const SizedBox(
                                width: 10,
                              ),

                              Expanded(
                                child: Text(
                                  L10n.get(
                                    "Your location helps AGRI KEY provide accurate weather, market and crop recommendations.",
                                    "നിങ്ങളുടെ സ്ഥലം AGRI KEYയ്ക്ക് കൃത്യമായ കാലാവസ്ഥയും മാർക്കറ്റ് വിവരങ്ങളും നൽകാൻ സഹായിക്കുന്നു.",
                                    "आपका स्थान AGRI KEY को सटीक मौसम और बाजार जानकारी देने में मदद करता है।",
                                    "உங்கள் இருப்பிடம் AGRI KEYக்கு துல்லியமான தகவல்களை வழங்க உதவுகிறது.",
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),

                      const SizedBox(
                        height: 20,
                      ),

                      SizedBox(
                        width:
                            double.infinity,
                        height: 55,

                        child:
                            ElevatedButton.icon(

                          onPressed: () async {
                            if (locationController.text.trim().isEmpty) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(
                                  content: Text(
                                    L10n.get(
                                      "Please enter location",
                                      "ദയവായി സ്ഥലം നൽകുക",
                                      "कृपया स्थान दर्ज करें",
                                      "இருப்பிடத்தை உள்ளிடவும்",
                                    ),
                                  ),
                                ),
                              );
                              return;
                            }

                            ref.read(locationProvider.notifier).update(
                              userLocation: locationController.text.trim(),
                            );

                            await TokenService.saveLocationConfirmed(true);
                            await TokenService.saveUserDetails(
                              userLocation: locationController.text.trim(),
                            );

                            if (!mounted) return;

                            if (ref.read(userProvider).userOccupation == "Buyer") {
                              Navigator.pushReplacement(
                                context,
                                MaterialPageRoute(
                                  builder: (context) =>
                                      const BuyerDashboardScreen(),
                                ),
                              );
                            } else {
                              // GPS-first flow: if GPS coordinates are available, go directly to farm map
                              if (AppState.latitude != 0.0 && AppState.longitude != 0.0) {
                                Navigator.pushReplacement(
                                  context,
                                  MaterialPageRoute(
                                    builder: (context) => FarmMapMeasurementScreen(
                                      plotName: 'Main Plot',
                                      initialCenter: LatLng(AppState.latitude, AppState.longitude),
                                      saveDirectlyToBackend: true,
                                    ),
                                  ),
                                );
                              } else {
                                Navigator.pushReplacement(
                                  context,
                                  MaterialPageRoute(
                                    builder: (context) =>
                                        const DashboardScreen(),
                                  ),
                                );
                              }
                            }
                          },

                          icon: const Icon(
                            Icons.check,
                          ),

                          label: Text(
                            L10n.get(
                              "Finish Setup",
                              "സജ്ജീകരണം പൂർത്തിയാക്കുക",
                              "सेटअप पूरा करें",
                              "அமைப்பை முடிக்கவும்",
                            ),
                          ),

                          style:
                              ElevatedButton
                                  .styleFrom(
                            backgroundColor:
                                Colors.green,
                            foregroundColor:
                                Colors.white,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}