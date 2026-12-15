`timescale 1ns/1ps
// Testbench of the pulse synchronizer example. clk_a 10 ns (first rising edge 5 ns); clk_b half period +HB (default 6 ns,
// first rising edge 7 ns); both resets are low from 0.5 to 22 ns; +Tn = the clk_a edge (ns) that samples pulse_a = 1.
module tb;
  logic clk_a=0, clk_b=0, rst_a_n=1, rst_b_n=1, pulse_a=0, pulse_b;
  integer hb, tend, ttrig[0:15], ntrig, i;
  initial begin
    if(!$value$plusargs("HB=%d", hb)) hb=6;
    if(!$value$plusargs("TEND=%d", tend)) tend=300;
    ntrig=0;
    for(i=0;i<16;i++) if($value$plusargs($sformatf("T%0d=%%d",i), ttrig[i])) ntrig=i+1;
  end
  initial begin #5; forever begin clk_a=1; #5; clk_a=0; #5; end end
  initial begin #7; forever begin clk_b=1; #(hb); clk_b=0; #(hb); end end
  initial begin #0.5; rst_a_n=0; rst_b_n=0; #21.5; rst_a_n=1; rst_b_n=1; end
  initial begin
    #0.1;
    for(i=0;i<ntrig;i++) begin
      #(ttrig[i]-5-$realtime); pulse_a=1; #10; pulse_a=0;
    end
  end
  pulse_sync_example #(.SYNC_STAGES(2), .RESET_VALUE(1)) u_dut(.clk_a, .rst_a_n, .pulse_a, .clk_b, .rst_b_n, .pulse_b);
  integer npulse=0;
  always @(posedge pulse_b) npulse++;
  initial begin
    $dumpfile("wave.vcd"); $dumpvars(0, tb);
    #(tend); $display("RESULT trig=%0d pulse_b=%0d", ntrig, npulse); $finish;
  end
endmodule
