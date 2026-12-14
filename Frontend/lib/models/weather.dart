class ForecastDay {
  final double? precipitationMm;
  final String date;
  final double minTemp;
  final double maxTemp;
  final String condition;
  final double rainfallProbability;
  final String? icon;

  ForecastDay({
    this.precipitationMm,
    required this.date,
    required this.minTemp,
    required this.maxTemp,
    required this.condition,
    this.rainfallProbability = 0.0,
    this.icon,
  });

  factory ForecastDay.fromJson(Map<String, dynamic> json) {
    return ForecastDay(
      precipitationMm: (json['precipitation_mm'] as num?)?.toDouble(),
      date: json['date'] as String? ?? '',
      minTemp: (json['min_temp'] as num?)?.toDouble() ?? 0.0,
      maxTemp: (json['max_temp'] as num?)?.toDouble() ?? 0.0,
      condition: json['condition'] as String? ?? 'Clear',
      rainfallProbability:
          (json['rainfall_probability'] as num?)?.toDouble() ?? 0.0,
      icon: json['icon'] as String?,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'date': date,
      'precipitation_mm': precipitationMm,
      'min_temp': minTemp,
      'max_temp': maxTemp,
      'condition': condition,
      'rainfall_probability': rainfallProbability,
      if (icon != null) 'icon': icon,
    };
  }
}

class WeatherData {
  final double? latitude, longitude, feelsLike, elevation;
  final int? utcOffsetSeconds;
  final bool? isDay;
  final String district;
  final String state;
  final double temperature;
  final String condition;
  final int humidity;
  final double windSpeedKmH;
  final double rainfallMm;
  final double? topsoilMoistureM3M3;
  final List<ForecastDay> forecast;
  final String? agriculturalAdvisory;
  final DateTime? updatedAt;

  WeatherData({
    this.latitude,
    this.longitude,
    this.feelsLike,
    this.elevation,
    this.utcOffsetSeconds,
    this.isDay,
    required this.district,
    required this.state,
    required this.temperature,
    required this.condition,
    required this.humidity,
    required this.windSpeedKmH,
    this.rainfallMm = 0.0,
    this.topsoilMoistureM3M3,
    this.forecast = const [],
    this.agriculturalAdvisory,
    this.updatedAt,
  });

  factory WeatherData.fromJson(Map<String, dynamic> json) {
    final rawForecast = json['forecast'] as List<dynamic>? ?? [];
    return WeatherData(
      latitude: (json['latitude'] as num?)?.toDouble(),
      longitude: (json['longitude'] as num?)?.toDouble(),
      feelsLike: (json['apparent_temperature'] as num?)?.toDouble(),
      elevation: (json['elevation'] as num?)?.toDouble(),
      utcOffsetSeconds: (json['utc_offset_seconds'] as num?)?.toInt(),
      isDay: json['is_day'] as bool?,
      district: json['district'] as String? ?? '',
      state: json['state'] as String? ?? '',
      temperature: (json['temperature'] as num?)?.toDouble() ?? 0.0,
      condition: json['condition'] as String? ?? 'Clear',
      humidity: (json['humidity'] as num?)?.toInt() ?? 0,
      windSpeedKmH: (json['wind_speed_kmh'] as num?)?.toDouble() ?? 0.0,
      rainfallMm: (json['rainfall_mm'] as num?)?.toDouble() ?? 0.0,
      topsoilMoistureM3M3:
          (json['soil_moisture_0_to_1cm_m3_m3'] as num?)?.toDouble(),
      forecast: rawForecast
          .map((f) => ForecastDay.fromJson(f as Map<String, dynamic>))
          .toList(),
      agriculturalAdvisory: json['agricultural_advisory'] as String?,
      updatedAt: json['updated_at'] != null
          ? DateTime.tryParse(json['updated_at'].toString())
          : null,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'district': district,
      'latitude': latitude,
      'longitude': longitude,
      'apparent_temperature': feelsLike,
      'elevation': elevation,
      'utc_offset_seconds': utcOffsetSeconds,
      'is_day': isDay,
      'state': state,
      'temperature': temperature,
      'condition': condition,
      'humidity': humidity,
      'wind_speed_kmh': windSpeedKmH,
      'rainfall_mm': rainfallMm,
      if (topsoilMoistureM3M3 != null)
        'soil_moisture_0_to_1cm_m3_m3': topsoilMoistureM3M3,
      'forecast': forecast.map((f) => f.toJson()).toList(),
      if (agriculturalAdvisory != null)
        'agricultural_advisory': agriculturalAdvisory,
      if (updatedAt != null) 'updated_at': updatedAt!.toIso8601String(),
    };
  }
}
