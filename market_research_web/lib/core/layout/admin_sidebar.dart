import 'package:flutter/material.dart';
import '../theme/ithute_theme.dart';

class AdminSidebar extends StatelessWidget {
  const AdminSidebar({
    super.key,
    required this.sections,
    required this.selected,
    required this.onSelected,
  });
  final List<(String, IconData, String)> sections;
  final int selected;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) => Container(
    width: 248,
    color: Colors.white,
    child: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Padding(
          padding: EdgeInsets.fromLTRB(12, 8, 12, 20),
          child: Text(
            'ADMIN WORKSPACE',
            style: TextStyle(
              color: muted,
              fontSize: 11,
              fontWeight: FontWeight.w800,
              letterSpacing: 1.4,
            ),
          ),
        ),
        for (var i = 0; i < sections.length; i++) ...[
          if (i == 1 || i == 3 || i == 9)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 20, 12, 8),
              child: Text(
                i == 3
                    ? 'RESEARCH & INSIGHTS'
                    : i == 9
                    ? 'CONFIGURATION'
                    : 'ADMISSIONS',
                style: const TextStyle(
                  color: muted,
                  fontSize: 10,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 1.2,
                ),
              ),
            ),
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Material(
              color: selected == i
                  ? const Color(0xffe0f2ef)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(12),
              child: ListTile(
                dense: true,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
                selected: selected == i,
                selectedColor: teal,
                leading: Icon(sections[i].$2, size: 20),
                title: Text(
                  sections[i].$1,
                  style: TextStyle(
                    fontWeight: selected == i
                        ? FontWeight.w700
                        : FontWeight.w500,
                  ),
                ),
                onTap: () => onSelected(i),
              ),
            ),
          ),
        ],
      ],
    ),
  );
}
