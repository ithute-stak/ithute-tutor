import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import 'application_data.dart';

String reviewDate(BuildContext context, DateTime timestamp, {bool time = false}) {
  final local = timestamp.toLocal();
  final format = MaterialLocalizations.of(context);
  final date = format.formatMediumDate(local);
  final year = local.year;
  if (!time) return '$date $year';
  return '$date $year  ·  ${format.formatTimeOfDay(TimeOfDay.fromDateTime(local))}';
}

extension StatusStyle on ApplicationStatus {
  Color get color => switch (this) {
    ApplicationStatus.submitted => const Color(0xff2e57a1),
    ApplicationStatus.review => const Color(0xff7352a3),
    ApplicationStatus.accepted => const Color(0xff08685e),
    ApplicationStatus.waiting => const Color(0xff915800),
    ApplicationStatus.rejected => const Color(0xffad3028),
    ApplicationStatus.withdrawn => muted,
  };
}

class StatusBadge extends StatelessWidget {
  const StatusBadge(this.status, {super.key});
  final ApplicationStatus status;
  @override
  Widget build(BuildContext context) => Container(
    decoration: BoxDecoration(
      color: status.color.withValues(alpha: .09),
      borderRadius: BorderRadius.circular(16),
    ),
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
    child: Text(
      status.label,
      style: TextStyle(color: status.color, fontWeight: FontWeight.w700, fontSize: 13),
    ),
  );
}

class CapacityBar extends StatelessWidget {
  const CapacityBar(this.places, {super.key});
  final IntakePlaces places;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(places.description, style: const TextStyle(fontWeight: FontWeight.w700)),
      if (places.capacity != null) ...[
        const SizedBox(height: 8),
        LinearProgressIndicator(
          value: places.accepted / places.capacity!,
          minHeight: 6,
          borderRadius: BorderRadius.circular(5),
          color: places.available ? teal : const Color(0xffb47607),
          backgroundColor: const Color(0xffdcebe7),
        ),
      ],
    ],
  );
}

class ApplicantRow extends StatelessWidget {
  const ApplicantRow({super.key, required this.item, required this.open});
  final ApplicationSummary item;
  final VoidCallback open;

  @override
  Widget build(BuildContext context) {
    final name = Text(
      item.name,
      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
    );
    final reference = Text(
      '#${item.id.substring(0, 8).toUpperCase()}',
      style: const TextStyle(color: muted, fontSize: 12, letterSpacing: .6),
    );
    final course = Text(item.course, style: const TextStyle(fontWeight: FontWeight.w600));
    final intake = Text(item.intake, style: const TextStyle(color: muted, fontSize: 13));
    final date = Text(
      reviewDate(context, item.submitted),
      style: const TextStyle(color: muted, fontSize: 13),
    );
    final badge = StatusBadge(item.status);
    const arrow = Icon(Icons.chevron_right_rounded, color: teal);
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: open,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
          child: LayoutBuilder(
            builder: (context, c) {
              if (c.maxWidth < 690)
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(child: name),
                        arrow,
                      ],
                    ),
                    const SizedBox(height: 5),
                    course,
                    intake,
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 10,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [badge, date, reference],
                    ),
                  ],
                );
              return Row(
                children: [
                  CircleAvatar(
                    radius: 20,
                    backgroundColor: const Color(0xffe1f4ef),
                    foregroundColor: teal,
                    child: Text(item.name.characters.first.toUpperCase()),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    flex: 4,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [name, reference],
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    flex: 4,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [course, intake],
                    ),
                  ),
                  const SizedBox(width: 8),
                  SizedBox(width: 139, child: date),
                  SizedBox(
                    width: 114,
                    child: Align(alignment: Alignment.centerLeft, child: badge),
                  ),
                  arrow,
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}
