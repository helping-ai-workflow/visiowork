// Generic fixture (own code): two parents that each instantiate a child named u_event, of different modules.
// RTL instance names are unique only within their parent, so a schematic of side_a and side_b on one page has two black boxes
// `u_event` (one under u_a, one under u_b). Used by tests/unit/test_blackbox_same_inst.py.

module ev_master (
  input  logic clk,
  input  logic req,
  output logic ack
);
  always_ff @(posedge clk) ack <= req;
endmodule

module ev_slave (
  input  logic clk,
  input  logic ack,
  output logic done
);
  always_ff @(posedge clk) done <= ack;
endmodule

module side_a (
  input  logic clk_a,
  input  logic req,
  output logic ack
);
  ev_master u_event (.clk(clk_a), .req(req), .ack(ack));
endmodule

module side_b (
  input  logic clk_b,
  input  logic ack_in,
  output logic done
);
  ev_slave u_event (.clk(clk_b), .ack(ack_in), .done(done));
endmodule

module twin_top (
  input  logic clk_a,
  input  logic clk_b,
  input  logic req,
  output logic done
);
  logic ack;
  side_a u_a (.clk_a(clk_a), .req(req), .ack(ack));
  side_b u_b (.clk_b(clk_b), .ack_in(ack), .done(done));
endmodule
