import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../features/dashboard/dashboard_bloc.dart';
import '../theme/ithute_theme.dart';

const desktopWidth = 900.0;

extension SectionDisplay on Section {
  (String, IconData, String) get info => switch (this) {
        Section.overview => ('Overview', Icons.dashboard_outlined, 'Key research indicators'),
        Section.applications => (
            'Student Applications',
            Icons.assignment_ind_outlined,
            'Review applicants and manage places by course intake'
          ),
        Section.intakes => (
            'Course Intakes',
            Icons.calendar_month_outlined,
            'Manage formal registration periods and tuition'
          ),
        Section.districts => (
            'District analysis',
            Icons.map_outlined,
            'Geographical demand across Lesotho'
          ),
        Section.courses => ('Courses', Icons.school_outlined, 'Learning interests and access'),
        Section.interests => (
            'Student interest',
            Icons.groups_outlined,
            'Readiness, affordability and schedules'
          ),
        Section.campus => (
            'Campus planning',
            Icons.location_city_outlined,
            'Campus ranking and site feasibility'
          ),
        Section.contacts => (
            'Contacts',
            Icons.contacts_outlined,
            'Consenting prospective students'
          ),
        Section.reports => ('Reports', Icons.description_outlined, 'Download research reports'),
        Section.settings => (
            'Survey Settings',
            Icons.settings_outlined,
            'Manage course selections and learning topics'
          ),
        Section.administrators => (
            'Administrators',
            Icons.admin_panel_settings_outlined,
            'Staff with access to Ithute Tutor research and admissions'
          ),
      };
  String? get group => switch (this) {
        Section.applications => 'ADMISSIONS',
        Section.districts => 'RESEARCH & INSIGHTS',
        Section.settings => 'CONFIGURATION',
        _ => null
      };
}

/// One set of destinations for the full sidebar, icon rail and phone drawer.
class AdminSidebar extends StatelessWidget {
  const AdminSidebar({super.key, this.drawer = false});
  final bool drawer;
  @override
  Widget build(BuildContext context) {
    final selected = context.select((DashboardBloc b) => b.state.section);
    final manage = context.select((DashboardBloc b) => b.state.canManageAdmins);
    final compact = context.select((DashboardBloc b) => b.state.collapsed) && !drawer;
    final motion = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 190);
    return AnimatedContainer(
      duration: motion,
      curve: Curves.easeOutCubic,
      width: drawer
          ? double.infinity
          : compact
              ? 76
              : 252,
      color: Colors.white,
      child: LayoutBuilder(builder: (context, size) {
        final rail = compact || size.maxWidth < 230;
        return ListView(
          padding: EdgeInsets.symmetric(horizontal: rail ? 10 : 14, vertical: 16),
          children: [
            if (!rail)
              Padding(
                  padding: const EdgeInsets.fromLTRB(10, 2, 0, 14),
                  child: Row(children: [
                    const Expanded(child: _Group('ADMIN WORKSPACE')),
                    if (drawer)
                      IconButton(
                          tooltip: 'Close navigation',
                          icon: const Icon(Icons.close),
                          onPressed: () => Scaffold.of(context).closeDrawer()),
                  ])),
            for (final section in Section.values.where((s) => s != Section.administrators || manage)) ...[
              if (section.group != null)
                if (rail)
                  const Divider(height: 22, indent: 8, endIndent: 8)
                else
                  Padding(
                      padding: const EdgeInsets.fromLTRB(10, 20, 0, 8),
                      child: _Group(section.group!)),
              Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: _DestinationTile(
                      section: section,
                      active: section == selected,
                      rail: rail,
                      onTap: () {
                        context.read<DashboardBloc>().add(SectionSelected(section));
                        if (drawer) Scaffold.of(context).closeDrawer();
                      })),
            ],
          ],
        );
      }),
    );
  }
}

class _Group extends StatelessWidget {
  const _Group(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Text(text,
      style: const TextStyle(
          color: muted, fontSize: 10.5, fontWeight: FontWeight.w800, letterSpacing: 1.2));
}

class _DestinationTile extends StatelessWidget {
  const _DestinationTile(
      {required this.section, required this.active, required this.rail, required this.onTap});
  final Section section;
  final bool active, rail;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) {
    final (label, icon, _) = section.info;
    final color = active ? Colors.white : ink;
    final tile = Semantics(
      button: true,
      selected: active,
      label: rail ? label : null,
      child: Material(
        color: active ? teal : Colors.transparent,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          key: ValueKey('nav-${section.name}'),
          borderRadius: BorderRadius.circular(12),
          onTap: onTap,
          child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 46),
              child: Padding(
                padding: EdgeInsets.symmetric(horizontal: rail ? 0 : 12, vertical: 8),
                child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  Icon(icon, size: 21, color: active ? Colors.white : muted),
                  if (!rail) ...[
                    const SizedBox(width: 12),
                    Expanded(
                        child: Text(label,
                            style: TextStyle(
                                fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                                fontSize: 14,
                                color: color)))
                  ],
                ]),
              )),
        ),
      ),
    );
    return rail ? Tooltip(message: label, excludeFromSemantics: true, child: tile) : tile;
  }
}
