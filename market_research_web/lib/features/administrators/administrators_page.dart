import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../core/layout/admin_sidebar.dart';
import '../../core/theme/ithute_theme.dart';
import '../../research_bloc.dart';
import '../../shared/widgets/panel.dart';
import '../dashboard/dashboard_bloc.dart';
import '../dashboard/section_refresh.dart';
import 'admin_bloc.dart';
import 'account_row.dart';
import 'registration_form.dart';

class AdministratorsPage extends StatelessWidget {
  const AdministratorsPage({super.key});

  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (context) => AdminBloc(context.read<ResearchRepository>())
          ..add(const AdminListRequested()),
        child: const _Directory(),
      );
}

class _Directory extends StatelessWidget {
  const _Directory();

  @override
  Widget build(BuildContext context) {
    final bloc = context.read<AdminBloc>();
    final desktop = MediaQuery.sizeOf(context).width >= desktopWidth &&
        defaultTargetPlatform != TargetPlatform.android &&
        defaultTargetPlatform != TargetPlatform.iOS;
    return SectionRefresh(
      section: Section.administrators,
      onRefresh: () => bloc.add(const AdminListRequested()),
      child: BlocBuilder<AdminBloc, AdminState>(builder: (context, state) {
        final editing = desktop && state.editing;
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (editing) ...[
            AdminRegistrationForm(state: state),
            const SizedBox(height: 16),
          ],
          if (state.created != null || state.notice != null) ...[
            Semantics(
              liveRegion: true,
              child: Container(
                decoration: BoxDecoration(
                  color: const Color(0xffdff5ed),
                  borderRadius: BorderRadius.circular(14),
                ),
                padding: const EdgeInsets.all(16),
                child: Row(children: [
                  const Icon(Icons.check_circle_outline, color: teal),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      state.notice ?? '${state.created} registered. Share the temporary password privately. '
                      'They must change it at first sign-in.',
                      style: const TextStyle(color: ink, height: 1.5),
                    ),
                  ),
                ]),
              ),
            ),
            const SizedBox(height: 16),
          ],
          IthutePanel(
            padding: EdgeInsets.all(desktop ? 22 : 14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                runSpacing: 12,
                spacing: 12,
                children: [
                  Text('Staff accounts (${state.accounts.length})',
                      style: const TextStyle(
                          fontSize: 19, fontWeight: FontWeight.w700, color: ink)),
                  if (desktop && !editing && (state.error == null || state.accounts.isNotEmpty))
                    FilledButton.icon(
                      onPressed: state.busy ? null : () => bloc.add(const AdminFormToggled()),
                      icon: const Icon(Icons.person_add_alt_1_outlined),
                      label: const Text('Register admin'),
                    ),
                ],
              ),
              if (state.busy && !editing)
                const Padding(
                  padding: EdgeInsets.only(top: 16),
                  child: LinearProgressIndicator(),
                ),
              if (state.error != null && !editing)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Text(state.error!,
                      style: TextStyle(color: Theme.of(context).colorScheme.error)),
                ),
              if (!state.busy && state.error == null && state.accounts.isEmpty)
                const Padding(
                  padding: EdgeInsets.only(top: 16),
                  child: Text('No Tutor administrators yet.', style: TextStyle(color: muted)),
                ),
              for (final account in state.accounts) ...[
                const Divider(height: 32, color: Color(0xffe0ebe8)),
                AccountRow(account: account, state: state, desktop: desktop),
              ],
            ]),
          ),
        ]);
      }),
    );
  }
}
