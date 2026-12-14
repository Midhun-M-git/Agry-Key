class DetectedLocation {
  final String locality;
  final String district;
  final String state;
  final String country;
  final String formattedAddress;

  const DetectedLocation({
    required this.locality,
    required this.district,
    required this.state,
    this.country = 'India',
    required this.formattedAddress,
  });

  Map<String, dynamic> toJson() => {
        'locality': locality,
        'district': district,
        'state': state,
        'country': country,
        'formattedAddress': formattedAddress,
      };
}

class MeasuredPlot {
  final double areaAcres;
  final double? lat;
  final double? lng;
  final DetectedLocation location;

  const MeasuredPlot({
    required this.areaAcres,
    required this.lat,
    required this.lng,
    required this.location,
  });

  double get areaHectares => areaAcres * 0.404686;
  double get areaCents => areaAcres * 100.0;

  Map<String, dynamic> toJson() => {
        'areaAcres': areaAcres,
        'areaHectares': areaHectares,
        'areaCents': areaCents,
        'perimeterMeters': 0.0,
        if (lat != null && lng != null) 'centroid': {'lat': lat, 'lng': lng},
        'vertices': [],
        'location': location.toJson(),
      };
}

class LiveFuelRates {
  final double? petrolInrPerLitre;
  final double? dieselInrPerLitre;
  final String cityOrDistrict;
  final String? observedDate;
  final String sourceLabel;
  final String? note;

  const LiveFuelRates({
    required this.petrolInrPerLitre,
    required this.dieselInrPerLitre,
    required this.cityOrDistrict,
    required this.observedDate,
    required this.sourceLabel,
    required this.note,
  });

  factory LiveFuelRates.fromJson(Map<String, dynamic> j) => LiveFuelRates(
        petrolInrPerLitre: (j['petrolInrPerLitre'] as num?)?.toDouble(),
        dieselInrPerLitre: (j['dieselInrPerLitre'] as num?)?.toDouble(),
        cityOrDistrict: (j['cityOrDistrict'] ?? '').toString(),
        observedDate: j['observedDate']?.toString(),
        sourceLabel: (j['sourceLabel'] ?? '').toString(),
        note: j['note']?.toString(),
      );
}

class WeatherForecastDay {
  final String date;
  final double minTempC;
  final double maxTempC;
  final double rainMm;
  final int? rainProbability;
  final String condition;

  const WeatherForecastDay({
    required this.date,
    required this.minTempC,
    required this.maxTempC,
    required this.rainMm,
    required this.rainProbability,
    required this.condition,
  });

  factory WeatherForecastDay.fromJson(Map<String, dynamic> j) =>
      WeatherForecastDay(
        date: (j['date'] ?? '').toString(),
        minTempC: (j['minTempC'] as num?)?.toDouble() ?? 20,
        maxTempC: (j['maxTempC'] as num?)?.toDouble() ?? 30,
        rainMm: (j['rainMm'] as num?)?.toDouble() ?? 0,
        rainProbability: (j['rainProbability'] as num?)?.toInt(),
        condition: (j['condition'] ?? 'Clear sky').toString(),
      );
}

class LiveWeatherData {
  final String source;
  final String timezone;
  final double temperatureC;
  final double feelsLikeC;
  final int humidityPct;
  final double rainMm;
  final double windKmh;
  final int weatherCode;
  final String condition;
  final bool isDay;
  final double? soilMoistureM3;
  final double? elevationMeters;
  final List<WeatherForecastDay> forecast;
  final List<String> advisories;
  final Map<String, dynamic> rawJson;

  const LiveWeatherData({
    required this.source,
    required this.timezone,
    required this.temperatureC,
    required this.feelsLikeC,
    required this.humidityPct,
    required this.rainMm,
    required this.windKmh,
    required this.weatherCode,
    required this.condition,
    required this.isDay,
    required this.soilMoistureM3,
    required this.elevationMeters,
    required this.forecast,
    required this.advisories,
    required this.rawJson,
  });

  factory LiveWeatherData.fromJson(Map<String, dynamic> j) {
    final cur = (j['current'] as Map<String, dynamic>?) ?? {};
    final fList = (j['forecast'] as List? ?? [])
        .whereType<Map<String, dynamic>>()
        .map(WeatherForecastDay.fromJson)
        .toList();
    return LiveWeatherData(
      source: (j['source'] ?? 'Open-Meteo').toString(),
      timezone: (j['timezone'] ?? 'Asia/Kolkata').toString(),
      temperatureC: (cur['temperatureC'] as num?)?.toDouble() ?? 0,
      feelsLikeC: (cur['feelsLikeC'] as num?)?.toDouble() ?? 0,
      humidityPct: (cur['humidityPct'] as num?)?.toInt() ?? 0,
      rainMm: (cur['rainMm'] as num?)?.toDouble() ?? 0,
      windKmh: (cur['windKmh'] as num?)?.toDouble() ?? 0,
      weatherCode: (cur['weatherCode'] as num?)?.toInt() ?? 0,
      condition: (cur['condition'] ?? 'Clear sky').toString(),
      isDay: cur['isDay'] != false,
      soilMoistureM3: (j['todaySoilMoistureM3'] as num?)?.toDouble(),
      elevationMeters: (j['elevationMeters'] as num?)?.toDouble(),
      forecast: fList,
      advisories: (j['advisories'] as List? ?? []).map((e) => e.toString()).toList(),
      rawJson: j,
    );
  }
}

class CropIncomePrediction {
  final String cropId;
  final String cropNameEn;
  final String cropNameLocal;
  final String seasonSuitability;
  final int? durationDays;
  final String? waterNeed;
  final int? suitabilityScore;
  final double? marketPriceInrPerKg;
  final int grossRevenueInr;
  final int? fuelAndMachineryInr;
  final int totalInputCostInr;
  final int expectedNetIncomeInr;
  final String rationaleLocal;
  final double? districtAcreSharePct;
  final bool hasFinancialEstimate;
  final String? recommendationTier;
  final String? priceSourceType;
  final String? priceObservationDate;
  final String? costCoverageStatus;
  final List<String> missingEvidence;

  const CropIncomePrediction({
    required this.cropId,
    required this.cropNameEn,
    required this.cropNameLocal,
    required this.seasonSuitability,
    required this.durationDays,
    required this.waterNeed,
    required this.suitabilityScore,
    required this.marketPriceInrPerKg,
    required this.grossRevenueInr,
    required this.fuelAndMachineryInr,
    required this.totalInputCostInr,
    required this.expectedNetIncomeInr,
    required this.rationaleLocal,
    required this.districtAcreSharePct,
    this.hasFinancialEstimate = true,
    this.recommendationTier,
    this.priceSourceType,
    this.priceObservationDate,
    this.costCoverageStatus,
    this.missingEvidence = const [],
  });

  factory CropIncomePrediction.fromJson(Map<String, dynamic> j) {
    final cb = (j['costBreakdown'] as Map<String, dynamic>?) ?? {};
    final rawNet = j['expectedNetIncomeInr'] as num?;
    return CropIncomePrediction(
      cropId: (j['cropId'] ?? '').toString(),
      cropNameEn: (j['cropNameEn'] ?? '').toString(),
      cropNameLocal: (j['cropNameLocal'] ?? j['cropNameEn'] ?? '').toString(),
      seasonSuitability: (j['seasonSuitability'] ?? '').toString(),
      durationDays: (j['durationDays'] as num?)?.toInt(),
      waterNeed: j['waterNeed']?.toString(),
      suitabilityScore: (j['suitabilityScore'] as num?)?.toInt(),
      marketPriceInrPerKg: (j['marketPriceInrPerKg'] as num?)?.toDouble(),
      grossRevenueInr: (j['grossRevenueInr'] as num?)?.toInt() ?? 0,
      fuelAndMachineryInr: (cb['fuelAndMachineryInr'] as num?)?.toInt(),
      totalInputCostInr: (cb['totalInputCostInr'] as num?)?.toInt() ?? 0,
      expectedNetIncomeInr: rawNet?.toInt() ?? 0,
      rationaleLocal: (j['rationaleLocal'] ?? '').toString(),
      districtAcreSharePct: (j['districtAcreSharePct'] as num?)?.toDouble(),
      hasFinancialEstimate: j['hasFinancialEstimate'] as bool? ?? (rawNet != null),
      recommendationTier: j['recommendationTier']?.toString(),
      priceSourceType: j['priceSourceType']?.toString(),
      priceObservationDate: j['priceObservationDate']?.toString(),
      costCoverageStatus: j['costCoverageStatus']?.toString(),
      missingEvidence: (j['missingEvidence'] as List? ?? []).map((e) => e.toString()).toList(),
    );
  }
}

class LiveMandiPriceItem {
  final String commodity;
  final String marketName;
  final double? modalPriceInrPerQuintal;
  final double? priceInrPerKg;
  final String sourceLabel;
  final String? observedDate;

  const LiveMandiPriceItem({
    required this.commodity,
    required this.marketName,
    required this.modalPriceInrPerQuintal,
    required this.priceInrPerKg,
    required this.sourceLabel,
    required this.observedDate,
  });

  factory LiveMandiPriceItem.fromJson(Map<String, dynamic> j) =>
      LiveMandiPriceItem(
        commodity: (j['commodity'] ?? '').toString(),
        marketName: (j['marketName'] ?? '').toString(),
        modalPriceInrPerQuintal:
            (j['modalPriceInrPerQuintal'] as num?)?.toDouble(),
        priceInrPerKg: (j['priceInrPerKg'] as num?)?.toDouble(),
        sourceLabel: (j['sourceLabel'] ?? '').toString(),
        observedDate: j['observedDate']?.toString(),
      );
}

class LiveFertilizerRate {
  final String name;
  final int? bagWeightKg;
  final double? mrpInrPerBag;
  final String sourceLabel;

  const LiveFertilizerRate({
    required this.name,
    required this.bagWeightKg,
    required this.mrpInrPerBag,
    required this.sourceLabel,
  });

  factory LiveFertilizerRate.fromJson(Map<String, dynamic> j) =>
      LiveFertilizerRate(
        name: (j['name'] ?? '').toString(),
        bagWeightKg: (j['bagWeightKg'] as num?)?.toInt(),
        mrpInrPerBag: (j['mrpInrPerBag'] as num?)?.toDouble(),
        sourceLabel: (j['sourceLabel'] ?? '').toString(),
      );
}

class FarmKnowledgeBase {
  final String locationLabel;
  final double plotAreaAcres;
  final String spokenOverviewLocal;
  final LiveFuelRates fuelRates;
  final List<LiveFertilizerRate> fertilizerRates;
  final List<LiveMandiPriceItem> mandiPrices;
  final CropIncomePrediction recommendedCrop;
  final List<CropIncomePrediction> alternativeCrops;

  const FarmKnowledgeBase({
    required this.locationLabel,
    required this.plotAreaAcres,
    required this.spokenOverviewLocal,
    required this.fuelRates,
    required this.fertilizerRates,
    required this.mandiPrices,
    required this.recommendedCrop,
    required this.alternativeCrops,
  });

  List<CropIncomePrediction> get allCrops => [recommendedCrop, ...alternativeCrops];

  factory FarmKnowledgeBase.fromJson(Map<String, dynamic> j) => FarmKnowledgeBase(
        locationLabel: (j['locationLabel'] ?? '').toString(),
        plotAreaAcres: (j['plotAreaAcres'] as num?)?.toDouble() ?? 1.0,
        spokenOverviewLocal: (j['spokenOverviewLocal'] ?? '').toString(),
        fuelRates: LiveFuelRates.fromJson(
          (j['fuelRates'] as Map<String, dynamic>?) ?? {},
        ),
        fertilizerRates: (j['fertilizerRates'] as List? ?? [])
            .whereType<Map<String, dynamic>>()
            .map(LiveFertilizerRate.fromJson)
            .toList(),
        mandiPrices: (j['mandiPrices'] as List? ?? [])
            .whereType<Map<String, dynamic>>()
            .map(LiveMandiPriceItem.fromJson)
            .toList(),
        recommendedCrop: CropIncomePrediction.fromJson(
          (j['recommendedCrop'] as Map<String, dynamic>?) ?? {},
        ),
        alternativeCrops: (j['alternativeCrops'] as List? ?? [])
            .whereType<Map<String, dynamic>>()
            .map(CropIncomePrediction.fromJson)
            .toList(),
      );
}

class FieldCopilotResponse {
  final String headlineLocal;
  final String strategicAdviceLocal;
  final List<String> immediateActionsLocal;
  final String riskWatchLocal;
  final String researchNoteEn;

  const FieldCopilotResponse({
    required this.headlineLocal,
    required this.strategicAdviceLocal,
    required this.immediateActionsLocal,
    required this.riskWatchLocal,
    required this.researchNoteEn,
  });

  factory FieldCopilotResponse.fromJson(Map<String, dynamic> j) =>
      FieldCopilotResponse(
        headlineLocal: (j['headlineLocal'] ?? '').toString(),
        strategicAdviceLocal: (j['strategicAdviceLocal'] ?? '').toString(),
        immediateActionsLocal: (j['immediateActionsLocal'] as List? ?? [])
            .map((e) => e.toString())
            .toList(),
        riskWatchLocal: (j['riskWatchLocal'] ?? '').toString(),
        researchNoteEn: (j['researchNoteEn'] ?? '').toString(),
      );
}

class OfficialScheme {
  final String id;
  final String name;
  final String ministry;
  final String benefitSummary;
  final String officialUrl;
  final String helpline;

  const OfficialScheme({
    required this.id,
    required this.name,
    required this.ministry,
    required this.benefitSummary,
    required this.officialUrl,
    required this.helpline,
  });

  factory OfficialScheme.fromJson(Map<String, dynamic> j) => OfficialScheme(
        id: (j['id'] ?? '').toString(),
        name: (j['name'] ?? '').toString(),
        ministry: (j['ministry'] ?? '').toString(),
        benefitSummary: (j['benefitSummary'] ?? '').toString(),
        officialUrl: (j['officialUrl'] ?? '').toString(),
        helpline: (j['helpline'] ?? '').toString(),
      );
}
