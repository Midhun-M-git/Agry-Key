import 'package:shared_preferences/shared_preferences.dart';
import '../core/app_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';

class ThemeSelectionScreen extends ConsumerStatefulWidget {
  const ThemeSelectionScreen({super.key});

  @override
  ConsumerState<ThemeSelectionScreen> createState() =>
      _ThemeSelectionScreenState();
}

class _ThemeSelectionScreenState extends ConsumerState<ThemeSelectionScreen> {
  String selectedTheme = AppState.selectedTheme;

  Widget themeCard(
    String themeName,
    Color color,
    IconData icon,
  ) {
    bool isSelected = selectedTheme == themeName;

    return GestureDetector(
      onTap: () {
        setState(() {
          selectedTheme = themeName;
        });
      },
      child: Container(
        margin: const EdgeInsets.all(8),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: isSelected
              ? color.withValues(alpha: 0.2)
              : Theme.of(context).colorScheme.surface,
          border: Border.all(
            color: isSelected ? color : Colors.grey.shade300,
            width: 2,
          ),
          borderRadius: BorderRadius.circular(16),
        ),
        child: Column(
          children: [
            Icon(
              icon,
              color: color,
              size: 40,
            ),
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                color: color.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Column(
                children: [
                  Text("Weather"),
                  Text("Market"),
                  Text("AI Assistant"),
                ],
              ),
            ),
            const SizedBox(height: 10),
            Text(
              themeName,
              textAlign: TextAlign.center,
              style: const TextStyle(
                fontWeight: FontWeight.bold,
              ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    return Scaffold(
      appBar: AppBar(
        title: const Text("Choose Theme"),
        centerTitle: true,
      ),
      body: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          children: [
            const SizedBox(height: 10),
            const Text(
              "Choose Your Theme",
              style: TextStyle(
                fontSize: 24,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 20),
            Expanded(
              child: LayoutBuilder(builder: (context, constraints) {
                final width = constraints.maxWidth;
                final columns = width >= 360 &&
                        MediaQuery.textScalerOf(context).scale(16) <= 20
                    ? 2
                    : 1;
                return SingleChildScrollView(
                    child: Wrap(
                        children: [
                  themeCard(
                    "Green Harvest",
                    Colors.green,
                    Icons.agriculture,
                  ),
                  themeCard(
                    "Golden Field",
                    Colors.orange,
                    Icons.grass,
                  ),
                  themeCard(
                    "Sky Weather",
                    Colors.blue,
                    Icons.cloud,
                  ),
                  themeCard(
                    "Organic Nature",
                    Colors.teal,
                    Icons.eco,
                  ),
                  themeCard(
                    "Night Mode",
                    Colors.black87,
                    Icons.dark_mode,
                  ),
                  themeCard(
                    "Bharat Theme",
                    Colors.deepOrange,
                    Icons.flag,
                  ),
                ]
                            .map((card) =>
                                SizedBox(width: width / columns, child: card))
                            .toList()));
              }),
            ),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                onPressed: () async {
                  final prefs = await SharedPreferences.getInstance();
                  if (!context.mounted) return;
                  await prefs.setString(AppTheme.preferenceKey, selectedTheme);
                  if (!context.mounted) return;
                  ref.read(userProvider.notifier).update(
                        selectedTheme: selectedTheme,
                      );

                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text(
                        "$selectedTheme Selected",
                      ),
                    ),
                  );

                  Navigator.maybePop(context);
                },
                child: const Text("Continue"),
              ),
            ),
            const SizedBox(height: 15),
          ],
        ),
      ),
    );
  }
}
