class Plot {
  double? get planningAcres {
    final measured = areaSqM;
    if (farmerConfirmed && measured != null && measured.isFinite && measured > 0) {
      return measured / 4046.8564224;
    }
    return acreage;
  }

  final int? id;
  final String plotName;
  final double? acreage;
  final double? areaHa;
  final double? areaSqM;
  final double? areaCents;
  final double? perimeterM;
  final String? soilType;
  final String? waterSource;
  final double? latitude;
  final double? longitude;
  final Map<String, dynamic>? boundaryGeoJson;
  final String? measurementMethod;
  final String? measurementSource;
  final DateTime? measuredAt;
  final Map<String, dynamic>? gpsAccuracyMetadata;
  final String? calculationVersion;
  final bool farmerConfirmed;
  final DateTime? farmerConfirmedAt;
  final String? geoId;
  final bool officialSurveyVerified;
  final List<String> cropsCurrentlyGrown;
  final bool? cropSowed;
  final String? currentCrop;
  final DateTime? sowedAt;

  Plot({
    this.id,
    required this.plotName,
    this.acreage,
    this.areaHa,
    this.areaSqM,
    this.areaCents,
    this.perimeterM,
    this.soilType,
    this.waterSource,
    this.latitude,
    this.longitude,
    this.boundaryGeoJson,
    this.measurementMethod,
    this.measurementSource,
    this.measuredAt,
    this.gpsAccuracyMetadata,
    this.calculationVersion,
    this.farmerConfirmed = false,
    this.farmerConfirmedAt,
    this.geoId,
    this.officialSurveyVerified = false,
    this.cropsCurrentlyGrown = const [],
    this.cropSowed,
    this.currentCrop,
    this.sowedAt,
  });

  factory Plot.fromJson(Map<String, dynamic> json) {
    final rawBoundary = json['boundary_geojson'];
    final rawGpsMeta = json['gps_accuracy_metadata'];
    final rawMeasuredAt = json['measured_at']?.toString();
    final rawConfirmedAt = json['farmer_confirmed_at']?.toString();
    final rawSowedAt = json['sowed_at']?.toString();
    final currentCrop = json['current_crop'] as String?;
    final cropSowed = json['crop_sowed'] as bool?;
    final parsedCrops = (json['crops_currently_grown'] as List<dynamic>?)
            ?.map((e) => e.toString())
            .toList() ??
        const <String>[];
    return Plot(
      id: (json['id'] as num?)?.toInt(),
      plotName: json['plot_name'] as String? ?? 'Main Plot',
      acreage: (json['acreage'] as num?)?.toDouble(),
      areaHa: (json['area_ha'] as num?)?.toDouble(),
      areaSqM: (json['area_sq_m'] as num?)?.toDouble(),
      areaCents: (json['area_cents'] as num?)?.toDouble(),
      perimeterM: (json['perimeter_m'] as num?)?.toDouble(),
      soilType: json['soil_type'] as String?,
      waterSource: json['water_source'] as String?,
      latitude: (json['latitude'] as num?)?.toDouble(),
      longitude: (json['longitude'] as num?)?.toDouble(),
      boundaryGeoJson: rawBoundary is Map
          ? Map<String, dynamic>.from(rawBoundary)
          : null,
      measurementMethod: json['measurement_method'] as String?,
      measurementSource: json['measurement_source'] as String?,
      measuredAt: rawMeasuredAt != null && rawMeasuredAt.isNotEmpty
          ? DateTime.tryParse(rawMeasuredAt)
          : null,
      gpsAccuracyMetadata: rawGpsMeta is Map
          ? Map<String, dynamic>.from(rawGpsMeta)
          : null,
      calculationVersion: json['calculation_version'] as String?,
      farmerConfirmed: json['farmer_confirmed'] as bool? ?? false,
      farmerConfirmedAt: rawConfirmedAt != null && rawConfirmedAt.isNotEmpty
          ? DateTime.tryParse(rawConfirmedAt)
          : null,
      geoId: json['geo_id'] as String?,
      officialSurveyVerified:
          json['official_survey_verified'] as bool? ?? false,
      cropsCurrentlyGrown: parsedCrops.isNotEmpty
          ? parsedCrops
          : (cropSowed == true && currentCrop != null && currentCrop.isNotEmpty
              ? [currentCrop]
              : const []),
      cropSowed: cropSowed,
      currentCrop: currentCrop,
      sowedAt: rawSowedAt != null && rawSowedAt.isNotEmpty
          ? DateTime.tryParse(rawSowedAt)
          : null,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      if (id != null) 'id': id,
      'plot_name': plotName,
      if (acreage != null) 'acreage': acreage,
      if (areaHa != null) 'area_ha': areaHa,
      if (areaSqM != null) 'area_sq_m': areaSqM,
      if (areaCents != null) 'area_cents': areaCents,
      if (perimeterM != null) 'perimeter_m': perimeterM,
      if (soilType != null) 'soil_type': soilType,
      if (waterSource != null) 'water_source': waterSource,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      if (boundaryGeoJson != null) 'boundary_geojson': boundaryGeoJson,
      if (measurementMethod != null) 'measurement_method': measurementMethod,
      if (measurementSource != null) 'measurement_source': measurementSource,
      if (measuredAt != null) 'measured_at': measuredAt!.toIso8601String(),
      if (gpsAccuracyMetadata != null)
        'gps_accuracy_metadata': gpsAccuracyMetadata,
      if (calculationVersion != null)
        'calculation_version': calculationVersion,
      'farmer_confirmed': farmerConfirmed,
      if (farmerConfirmedAt != null)
        'farmer_confirmed_at': farmerConfirmedAt!.toIso8601String(),
      if (geoId != null) 'geo_id': geoId,
      'official_survey_verified': officialSurveyVerified,
      'crops_currently_grown': cropsCurrentlyGrown,
      if (cropSowed != null) 'crop_sowed': cropSowed,
      if (currentCrop != null) 'current_crop': currentCrop,
      if (sowedAt != null) 'sowed_at': sowedAt!.toIso8601String(),
    };
  }

  /// Serializes strictly to backend `PlotInputSchema` for `POST /api/v1/onboarding/farm`.
  Map<String, dynamic> toOnboardingJson() {
    return {
      'plot_name': plotName,
      if (acreage != null) 'acreage': acreage,
      'soil_type': soilType ?? '',
      'water_source': waterSource ?? '',
      'crops_currently_grown': cropsCurrentlyGrown,
      if (cropSowed != null) 'crop_sowed': cropSowed,
      if (currentCrop != null) 'current_crop': currentCrop,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      if (boundaryGeoJson != null) 'boundary_geojson': boundaryGeoJson,
      if (measurementMethod != null) 'measurement_method': measurementMethod,
      if (measurementSource != null) 'measurement_source': measurementSource,
      if (measuredAt != null) 'measured_at': measuredAt!.toIso8601String(),
      if (gpsAccuracyMetadata != null)
        'gps_accuracy_metadata': gpsAccuracyMetadata,
      if (boundaryGeoJson != null) 'farmer_confirmed': farmerConfirmed,
    };
  }
}

class PlotBoundaryMeasurementDto {
  final bool valid;
  final double areaSqM;
  final double areaAcres;
  final double areaCents;
  final double areaHa;
  final double perimeterM;
  final double centroidLat;
  final double centroidLon;
  final int vertexCount;
  final Map<String, dynamic> boundaryGeoJson;
  final String calculationVersion;

  const PlotBoundaryMeasurementDto({
    required this.valid,
    required this.areaSqM,
    required this.areaAcres,
    required this.areaCents,
    required this.areaHa,
    required this.perimeterM,
    required this.centroidLat,
    required this.centroidLon,
    required this.vertexCount,
    required this.boundaryGeoJson,
    required this.calculationVersion,
  });

  factory PlotBoundaryMeasurementDto.fromJson(Map<String, dynamic> json) {
    final rawBoundary = json['boundary_geojson'];
    return PlotBoundaryMeasurementDto(
      valid: json['valid'] as bool? ?? true,
      areaSqM: (json['area_sq_m'] as num).toDouble(),
      areaAcres: (json['area_acres'] as num).toDouble(),
      areaCents: (json['area_cents'] as num).toDouble(),
      areaHa: (json['area_ha'] as num).toDouble(),
      perimeterM: (json['perimeter_m'] as num).toDouble(),
      centroidLat: (json['centroid_lat'] as num).toDouble(),
      centroidLon: (json['centroid_lon'] as num).toDouble(),
      vertexCount: (json['vertex_count'] as num).toInt(),
      boundaryGeoJson: rawBoundary is Map
          ? Map<String, dynamic>.from(rawBoundary)
          : const {},
      calculationVersion:
          json['calculation_version'] as String? ?? 'wgs84-geodesic-v1.0',
    );
  }
}

class Livestock {
  final int? id;
  final String animalType;
  final String? breed;
  final int headCount;
  final String purpose;

  Livestock({
    this.id,
    required this.animalType,
    this.breed,
    required this.headCount,
    this.purpose = 'DAIRY',
  });

  factory Livestock.fromJson(Map<String, dynamic> json) {
    return Livestock(
      id: json['id'] as int?,
      animalType: json['animal_type'] as String? ?? 'Cow',
      breed: json['breed'] as String?,
      headCount: (json['head_count'] as num?)?.toInt() ?? 1,
      purpose: json['purpose'] as String? ?? 'DAIRY',
    );
  }

  Map<String, dynamic> toJson() {
    return {
      if (id != null) 'id': id,
      'animal_type': animalType,
      if (breed != null) 'breed': breed,
      'head_count': headCount,
      'purpose': purpose,
    };
  }
}

class Poultry {
  final int? id;
  final String birdType;
  final int birdCount;
  final String purpose;

  Poultry({
    this.id,
    required this.birdType,
    required this.birdCount,
    this.purpose = 'EGGS',
  });

  factory Poultry.fromJson(Map<String, dynamic> json) {
    return Poultry(
      id: json['id'] as int?,
      birdType: json['bird_type'] as String? ?? 'Hen',
      birdCount: (json['bird_count'] as num?)?.toInt() ?? 10,
      purpose: json['purpose'] as String? ?? 'EGGS',
    );
  }

  Map<String, dynamic> toJson() {
    return {
      if (id != null) 'id': id,
      'bird_type': birdType,
      'bird_count': birdCount,
      'purpose': purpose,
    };
  }
}

class Aquaculture {
  final int? id;
  final String pondName;
  final double pondSizeAcres;
  final String fishSpecies;
  final String waterType;

  Aquaculture({
    this.id,
    required this.pondName,
    required this.pondSizeAcres,
    required this.fishSpecies,
    this.waterType = 'FRESHWATER',
  });

  factory Aquaculture.fromJson(Map<String, dynamic> json) {
    return Aquaculture(
      id: json['id'] as int?,
      pondName: json['pond_name'] as String? ?? 'Main Pond',
      pondSizeAcres: (json['pond_size_acres'] as num?)?.toDouble() ?? 0.5,
      fishSpecies: json['fish_species'] as String? ?? 'Rohu',
      waterType: json['water_type'] as String? ?? 'FRESHWATER',
    );
  }

  Map<String, dynamic> toJson() {
    return {
      if (id != null) 'id': id,
      'pond_name': pondName,
      'pond_size_acres': pondSizeAcres,
      'fish_species': fishSpecies,
      'water_type': waterType,
    };
  }
}

class FarmPortfolio {
  final List<Plot> plots;
  final List<Livestock> livestock;
  final List<Poultry> poultry;
  final List<Aquaculture> aquaculture;

  FarmPortfolio({
    this.plots = const [],
    this.livestock = const [],
    this.poultry = const [],
    this.aquaculture = const [],
  });

  factory FarmPortfolio.fromJson(Map<String, dynamic> json) {
    final rawPlots = json['plots'] as List<dynamic>? ?? [];
    final rawLivestock = json['livestock'] as List<dynamic>? ?? [];
    final rawPoultry = json['poultry'] as List<dynamic>? ?? [];
    final rawAqua = json['aquaculture'] as List<dynamic>? ?? [];

    return FarmPortfolio(
      plots: rawPlots.map((e) => Plot.fromJson(e as Map<String, dynamic>)).toList(),
      livestock: rawLivestock.map((e) => Livestock.fromJson(e as Map<String, dynamic>)).toList(),
      poultry: rawPoultry.map((e) => Poultry.fromJson(e as Map<String, dynamic>)).toList(),
      aquaculture: rawAqua.map((e) => Aquaculture.fromJson(e as Map<String, dynamic>)).toList(),
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'plots': plots.map((e) => e.toJson()).toList(),
      'livestock': livestock.map((e) => e.toJson()).toList(),
      'poultry': poultry.map((e) => e.toJson()).toList(),
      'aquaculture': aquaculture.map((e) => e.toJson()).toList(),
    };
  }
}

class SavedSoilHealthCard {
  final int id;
  final int? plotId;
  final String? shcNumber;
  final double? phLevel;
  final double? organicCarbonPercent;
  final String? nitrogenStatus;
  final String? phosphorusStatus;
  final String? potassiumStatus;
  final String? testingLabName;
  final DateTime? issueDate;

  const SavedSoilHealthCard({
    required this.id,
    this.plotId,
    this.shcNumber,
    this.phLevel,
    this.organicCarbonPercent,
    this.nitrogenStatus,
    this.phosphorusStatus,
    this.potassiumStatus,
    this.testingLabName,
    this.issueDate,
  });

  factory SavedSoilHealthCard.fromJson(Map<String, dynamic> json) {
    final rawDate = json['issue_date']?.toString();
    return SavedSoilHealthCard(
      id: (json['id'] as num?)?.toInt() ?? 0,
      plotId: (json['plot_id'] as num?)?.toInt(),
      shcNumber: json['shc_number'] as String?,
      phLevel: (json['ph_level'] as num?)?.toDouble(),
      organicCarbonPercent: (json['organic_carbon_percent'] as num?)?.toDouble(),
      nitrogenStatus: json['nitrogen_status'] as String?,
      phosphorusStatus: json['phosphorus_status'] as String?,
      potassiumStatus: json['potassium_status'] as String?,
      testingLabName: json['testing_lab_name'] as String?,
      issueDate: rawDate != null && rawDate.isNotEmpty ? DateTime.tryParse(rawDate) : null,
    );
  }
}

class SavedFarmProfile {
  final int farmerProfileId;
  final String? state;
  final String? district;
  final String? subDistrict;
  final String? village;
  final double? latitude;
  final double? longitude;
  final dynamic voicePreference;
  final List<Plot> plots;
  final List<Livestock> livestock;
  final List<Poultry> poultry;
  final List<Aquaculture> aquaculture;
  final double? totalAcreage;
  final double? totalAreaHa;
  final bool farmAreaComplete;
  final List<String> warnings;
  final String? defaultSoilType;
  final String? defaultWaterSource;
  final bool? irrigationAvailableInferred;
  final SavedSoilHealthCard? latestSoilHealthCard;
  final Map<String, int> unitCounts;

  const SavedFarmProfile({
    required this.farmerProfileId,
    this.state,
    this.district,
    this.subDistrict,
    this.village,
    this.latitude,
    this.longitude,
    this.voicePreference,
    this.plots = const [],
    this.livestock = const [],
    this.poultry = const [],
    this.aquaculture = const [],
    this.totalAcreage,
    this.totalAreaHa,
    this.farmAreaComplete = true,
    this.warnings = const [],
    this.defaultSoilType,
    this.defaultWaterSource,
    this.irrigationAvailableInferred,
    this.latestSoilHealthCard,
    this.unitCounts = const {},
  });

  Plot? get primaryPlot {
    final candidates = plots.where((p) => p.farmerConfirmed &&
        validCoordinates(p.latitude, p.longitude)).toList()
      ..sort((a, b) {
        final order = (b.measuredAt?.millisecondsSinceEpoch ?? 0)
            .compareTo(a.measuredAt?.millisecondsSinceEpoch ?? 0);
        return order != 0 ? order : (b.id ?? 0).compareTo(a.id ?? 0);
      });
    return candidates.firstOrNull;
  }

  static bool validCoordinates(double? lat, double? lng) =>
      lat != null && lng != null && lat != 0 && lng != 0 &&
      lat.abs() <= 90 && lng.abs() <= 180;

  bool get hasLocation =>
      (state?.trim().isNotEmpty ?? false) && (district?.trim().isNotEmpty ?? false);

  factory SavedFarmProfile.fromJson(Map<String, dynamic> json) {
    final rawPlots = json['plots'] as List<dynamic>? ?? const [];
    final rawLivestock = json['livestock'] as List<dynamic>? ?? const [];
    final rawPoultry = json['poultry'] as List<dynamic>? ?? const [];
    final rawAqua = json['aquaculture'] as List<dynamic>? ?? const [];
    final rawWarnings = json['warnings'] as List<dynamic>? ?? const [];
    final rawCounts = json['unit_counts'] as Map<String, dynamic>? ?? const {};
    final rawShc = json['latest_soil_health_card'] as Map<String, dynamic>?;

    final parsedCounts = <String, int>{};
    for (final entry in rawCounts.entries) {
      final v = entry.value;
      if (v is num) {
        parsedCounts[entry.key] = v.toInt();
      }
    }

    return SavedFarmProfile(
      farmerProfileId: (json['farmer_profile_id'] as num?)?.toInt() ?? 0,
      state: json['state'] as String?,
      district: json['district'] as String?,
      subDistrict: json['sub_district'] as String?,
      village: json['village'] as String?,
      latitude: (json['latitude'] as num?)?.toDouble(),
      longitude: (json['longitude'] as num?)?.toDouble(),
      voicePreference: json['voice_preference'],
      plots: rawPlots
          .whereType<Map<String, dynamic>>()
          .map(Plot.fromJson)
          .toList(),
      livestock: rawLivestock
          .whereType<Map<String, dynamic>>()
          .map(Livestock.fromJson)
          .toList(),
      poultry: rawPoultry
          .whereType<Map<String, dynamic>>()
          .map(Poultry.fromJson)
          .toList(),
      aquaculture: rawAqua
          .whereType<Map<String, dynamic>>()
          .map(Aquaculture.fromJson)
          .toList(),
      totalAcreage: (json['total_acreage'] as num?)?.toDouble(),
      totalAreaHa: (json['total_area_ha'] as num?)?.toDouble(),
      farmAreaComplete: json['farm_area_complete'] as bool? ?? true,
      warnings: rawWarnings.map((w) => w.toString()).toList(),
      defaultSoilType: json['default_soil_type'] as String?,
      defaultWaterSource: json['default_water_source'] as String?,
      irrigationAvailableInferred: json['irrigation_available_inferred'] as bool?,
      latestSoilHealthCard:
          rawShc != null ? SavedSoilHealthCard.fromJson(rawShc) : null,
      unitCounts: parsedCounts,
    );
  }
}

class FarmOnboardingRequestDto {
  final String state;
  final String district;
  final double? latitude;
  final double? longitude;
  final List<Plot> plots;
  final List<Livestock>? livestock;
  final List<Poultry>? poultry;
  final List<Aquaculture>? aquaculture;

  const FarmOnboardingRequestDto({
    required this.state,
    required this.district,
    this.latitude,
    this.longitude,
    this.plots = const [],
    this.livestock,
    this.poultry,
    this.aquaculture,
  });

  Map<String, dynamic> toJson() {
    return {
      'state': state,
      'district': district,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      'plots': plots.map((p) => p.toOnboardingJson()).toList(),
      if (livestock != null) 'livestock': livestock!.map((l) => l.toJson()).toList(),
      if (poultry != null) 'poultry': poultry!.map((p) => p.toJson()).toList(),
      if (aquaculture != null) 'aquaculture': aquaculture!.map((a) => a.toJson()).toList(),
    };
  }
}

class FarmOnboardingResult {
  final String status;
  final int farmerProfileId;
  final List<String> configuredUnits;
  final String summaryMessage;

  const FarmOnboardingResult({
    required this.status,
    required this.farmerProfileId,
    this.configuredUnits = const [],
    this.summaryMessage = '',
  });

  factory FarmOnboardingResult.fromJson(Map<String, dynamic> json) {
    final rawUnits = json['configured_units'] as List<dynamic>? ?? const [];
    return FarmOnboardingResult(
      status: json['status'] as String? ?? 'success',
      farmerProfileId: (json['farmer_profile_id'] as num?)?.toInt() ?? 0,
      configuredUnits: rawUnits.map((e) => e.toString()).toList(),
      summaryMessage: json['summary_message'] as String? ?? '',
    );
  }
}

