import 'features/dashboard/dashboard_bloc.dart';
import 'features/dashboard/section_refresh.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

class ContactState {
  const ContactState(
      {this.name = '',
      this.phone = '',
      this.adult = false,
      this.consent = false,
      this.busy = false,
      this.done = false,
      this.error});
  final String name, phone;
  final bool adult, consent, busy, done;
  final String? error;
  bool get valid =>
      name.trim().length >= 2 &&
      RegExp(r'^(\+266|266)?[0-9]{8}$').hasMatch(phone.replaceAll(RegExp(r'[ ()-]'), '')) &&
      adult &&
      consent;
}

sealed class ContactEvent {
  const ContactEvent();
}

class ContactChanged extends ContactEvent {
  const ContactChanged({this.name, this.phone, this.adult, this.consent});
  final String? name, phone;
  final bool? adult, consent;
}

class ContactSubmitted extends ContactEvent {
  const ContactSubmitted();
}

class ContactBloc extends Bloc<ContactEvent, ContactState> {
  ContactBloc(this.repo, this.reference) : super(const ContactState()) {
    on<ContactChanged>((e, emit) {
      if (state.busy || state.done) return;
      emit(ContactState(
          name: e.name ?? state.name,
          phone: e.phone ?? state.phone,
          adult: e.adult ?? state.adult,
          consent: e.consent ?? state.consent));
    });
    on<ContactSubmitted>(_submit);
  }
  final ResearchRepository repo;
  final String reference;
  Future<void> _submit(ContactSubmitted event, Emitter<ContactState> emit) async {
    final s = state;
    if (!s.valid || s.busy || s.done) return;
    emit(ContactState(
        name: s.name, phone: s.phone, adult: s.adult, consent: s.consent, busy: true));
    try {
      await repo.registerContact({
        'response_id': reference,
        'full_name': s.name.trim(),
        'phone': s.phone,
        'adult': s.adult,
        'consent': s.consent
      });
      if (!emit.isDone) emit(const ContactState(done: true));
    } catch (e) {
      if (!emit.isDone)
        emit(ContactState(
            name: s.name,
            phone: s.phone,
            adult: s.adult,
            consent: s.consent,
            error: e is ResearchFailure && e.status == 409
                ? 'Contact already registered for this response.'
                : 'Could not register. Please check your details and try again.'));
    }
  }
}

class ContactPanel extends StatelessWidget {
  const ContactPanel({super.key, required this.reference});
  final String reference;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (context) => ContactBloc(context.read<ResearchRepository>(), reference),
        child: BlocBuilder<ContactBloc, ContactState>(builder: (context, s) {
          final bloc = context.read<ContactBloc>();
          return Card(
              child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: AnimatedSize(
                      duration: const Duration(milliseconds: 250),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        if (s.done)
                          const Text('Contact preference saved. Thank you!',
                              style: TextStyle(fontWeight: FontWeight.bold))
                        else ...[
                          const Text('Want enrolment updates?',
                              style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
                          const Text(
                              'Optional. Your survey is already complete. Provide contact details only if you want Ithute to contact you about future enrolment.'),
                          const SizedBox(height: 12),
                          TextFormField(
                              enabled: !s.busy,
                              maxLength: 120,
                              decoration: const InputDecoration(labelText: 'Full name'),
                              onChanged: (v) => bloc.add(ContactChanged(name: v))),
                          TextFormField(
                              enabled: !s.busy,
                              maxLength: 30,
                              keyboardType: TextInputType.phone,
                              decoration: const InputDecoration(
                                  labelText: 'Lesotho phone number', hintText: '+266 12345678'),
                              onChanged: (v) => bloc.add(ContactChanged(phone: v))),
                          CheckboxListTile(
                              contentPadding: EdgeInsets.zero,
                              value: s.adult,
                              onChanged:
                                  s.busy ? null : (v) => bloc.add(ContactChanged(adult: v)),
                              title: const Text('I am 18 or older')),
                          CheckboxListTile(
                              contentPadding: EdgeInsets.zero,
                              value: s.consent,
                              onChanged:
                                  s.busy ? null : (v) => bloc.add(ContactChanged(consent: v)),
                              title:
                                  const Text('I agree to Ithute contacting me about enrolment')),
                          if (s.error != null)
                            Text(s.error!,
                                style: TextStyle(color: Theme.of(context).colorScheme.error)),
                          FilledButton(
                              onPressed: s.valid && !s.busy
                                  ? () => bloc.add(const ContactSubmitted())
                                  : null,
                              child: Text(s.busy ? 'Saving…' : 'Request enrolment updates')),
                        ]
                      ]))));
        }),
      );
}

sealed class DirectoryEvent {
  const DirectoryEvent();
}

class ContactSearchChanged extends DirectoryEvent {
  const ContactSearchChanged(this.term);
  final String term;
}

class ContactsRequested extends DirectoryEvent {
  const ContactsRequested({this.district, this.offset = 0});
  final int offset;
  final String? district;
}

class ContactsHidden extends DirectoryEvent {
  const ContactsHidden();
}

class DirectoryState {
  const DirectoryState({this.query = '', this.district = '', this.data = const {}});
  final String query, district;
  final Map<String, dynamic> data;
}

class DirectoryBloc extends Bloc<DirectoryEvent, DirectoryState> {
  DirectoryBloc(ResearchRepository repo) : super(const DirectoryState()) {
    on<ContactSearchChanged>((event, emit) {
      emit(DirectoryState(query: event.term, district: state.district, data: state.data));
    });
    on<ContactsHidden>((_, emit) {
      ++_generation;
      emit(DirectoryState(query: state.query, district: state.district));
    });
    on<ContactsRequested>((event, emit) async {
      final generation = ++_generation;
      final query = state.query;
      final district = event.district ?? state.district;
      final offset = event.offset;
      DirectoryState next(Map<String, dynamic> data) =>
          DirectoryState(query: query, district: district, data: data);
      emit(next({'loading': true}));
      try {
        final params = Uri(queryParameters: {
          'limit': '$pageSize',
          'offset': '$offset',
          'q': query,
          'district': district
        }).query;
        final data = await repo.get('contacts?$params');
        if (!emit.isDone && generation == _generation) emit(next({...data, 'offset': offset}));
      } catch (_) {
        if (!emit.isDone && generation == _generation) emit(next({'error': true}));
      }
    });
  }
  final int pageSize = 20;
  int _generation = 0;
}

class ContactDirectory extends StatelessWidget {
  const ContactDirectory({super.key});
  static const districts = [
    'Maseru',
    'Leribe',
    'Berea',
    'Botha-Bothe',
    'Mafeteng',
    "Mohale's Hoek",
    'Quthing',
    "Qacha's Nek",
    'Thaba-Tseka',
    'Mokhotlong'
  ];
  @override
  Widget build(BuildContext context) => BlocProvider(
      create: (context) => DirectoryBloc(context.read<ResearchRepository>()),
      child: BlocBuilder<DirectoryBloc, DirectoryState>(builder: (context, state) {
        final s = state.data;
        final bloc = context.read<DirectoryBloc>();
        final items = s['items'] as List? ?? [];
        final offset = s['offset'] as int? ?? 0;
        final total = s['total'] as int? ?? 0;
        final busy = s['loading'] == true;
        return SectionRefresh(
            section: Section.contacts,
            onRefresh: () {
              if (!busy) bloc.add(ContactsRequested(offset: offset));
            },
            child: Card(
                child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      const Text('Prospective students',
                          style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
                      const Text(
                          'Private, consented contact details. Phone numbers are not verified.'),
                      const SizedBox(height: 16),
                      TextFormField(
                          initialValue: state.query,
                          maxLength: 120,
                          enabled: !busy,
                          decoration: const InputDecoration(
                              labelText: 'Search name or phone', prefixIcon: Icon(Icons.search)),
                          onChanged: (v) => bloc.add(ContactSearchChanged(v)),
                          onFieldSubmitted: (_) => bloc.add(const ContactsRequested())),
                      const SizedBox(height: 8),
                      DropdownButtonFormField<String>(
                          initialValue: state.district,
                          isExpanded: true,
                          decoration: const InputDecoration(labelText: 'District'),
                          items: [
                            const DropdownMenuItem(value: '', child: Text('All districts')),
                            for (final district in districts)
                              DropdownMenuItem(value: district, child: Text(district))
                          ],
                          onChanged: busy
                              ? null
                              : (v) {
                                  bloc.add(ContactsRequested(district: v ?? ''));
                                }),
                      const SizedBox(height: 8),
                      Wrap(spacing: 8, runSpacing: 8, children: [
                        FilledButton.icon(
                            onPressed: busy ? null : () => bloc.add(const ContactsRequested()),
                            icon: const Icon(Icons.search),
                            label: Text(s.isEmpty ? 'View contacts' : 'Apply filters')),
                        if (!s.isEmpty)
                          OutlinedButton(
                              onPressed: () => bloc.add(const ContactsHidden()),
                              child: const Text('Hide contacts')),
                      ]),
                      if (busy) const LinearProgressIndicator(),
                      if (s['error'] == true)
                        const Text('Could not load contacts. Please retry.'),
                      if (s.containsKey('items')) ...[
                        const SizedBox(height: 12),
                        Text(total == 0
                            ? 'No matching contacts.'
                            : 'Showing ${offset + 1}–${offset + items.length} of $total contacts'),
                        for (final item in items)
                          ListTile(
                              contentPadding: EdgeInsets.zero,
                              title: Text(item['full_name'].toString()),
                              subtitle: Text(
                                  "${item['phone']} · ${item['district']}\nCampus: ${item['campus'] ?? 'Not specified'}")),
                        Wrap(spacing: 8, runSpacing: 8, children: [
                          OutlinedButton(
                              onPressed: offset > 0
                                  ? () =>
                                      bloc.add(ContactsRequested(offset: offset - bloc.pageSize))
                                  : null,
                              child: const Text('Previous')),
                          OutlinedButton(
                              onPressed: offset + bloc.pageSize < total
                                  ? () =>
                                      bloc.add(ContactsRequested(offset: offset + bloc.pageSize))
                                  : null,
                              child: const Text('Next')),
                        ]),
                      ],
                    ]))));
      }));
}
