import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// Image diagnosis is unavailable until an image model is connected and validated.
class DiseaseDetectionScreen extends StatelessWidget {
  const DiseaseDetectionScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Crop health'),
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
      ),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.image_search_outlined, size: 56, color: Colors.green),
              const SizedBox(height: 16),
              const Text(
                'Photo diagnosis is not available yet.',
                style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              const Text(
                'Agry-Key has no validated image diagnosis service connected. Ask the farm advisor about symptoms, or contact a local agricultural officer.',
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: () => context.pushNamed('ai-assistant'),
                icon: const Icon(Icons.chat_outlined),
                label: const Text('Ask the farm advisor'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
